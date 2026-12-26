"""Automatic repository inspector for ResolveQ (Iteration 1).

Inspects README, structure, languages, manifests, lockfiles, entry points, API routes,
tests, frontend/backend separation, database indicators, and Git history.
Explicitly distinguishes *detected* technologies from *executably supported* runtimes.
"""
from __future__ import annotations

import json
import os
import re
from collections import Counter
from pathlib import Path
from typing import Any

from app.services.project_detector import DetectionError, UnsupportedProjectError, detect_project

SKIP_DIRS = {".git", "node_modules", ".venv", "venv", "__pycache__", ".next", "dist", "build", ".pytest_cache", "coverage"}

EXT_TO_LANG = {
    ".py": "Python",
    ".ts": "TypeScript",
    ".tsx": "TypeScript",
    ".js": "JavaScript",
    ".jsx": "JavaScript",
    ".mjs": "JavaScript",
    ".cjs": "JavaScript",
    ".html": "HTML",
    ".htm": "HTML",
    ".css": "CSS",
    ".scss": "SCSS",
    ".sql": "SQL",
    ".go": "Go",
    ".rs": "Rust",
    ".java": "Java",
    ".rb": "Ruby",
    ".php": "PHP",
    ".cs": "C#",
}

EXECUTABLY_SUPPORTED = {"fastapi", "express", "nodejs", "vite-react", "nextjs", "static-web"}

DB_INDICATORS = {
    "sqlalchemy": "SQLAlchemy",
    "aiosqlite": "SQLite (aiosqlite)",
    "sqlite3": "SQLite",
    "psycopg": "PostgreSQL",
    "asyncpg": "PostgreSQL (asyncpg)",
    "prisma": "Prisma ORM",
    "mongoose": "MongoDB (Mongoose)",
    "mongodb": "MongoDB",
    "pg": "PostgreSQL (pg)",
    "mysql": "MySQL",
    "redis": "Redis",
    "drizzle-orm": "Drizzle ORM",
    "sequelize": "Sequelize ORM",
}

FASTAPI_ROUTE_RE = re.compile(r'@\w+\.(get|post|put|patch|delete)\(\s*["\']([^"\']+)["\']', re.I)
EXPRESS_ROUTE_RE = re.compile(r'\b(?:app|router)\.(get|post|put|patch|delete)\(\s*["\']([^"\']+)["\']', re.I)


def inspect_repository(
    repo_path: str | Path,
    *,
    repo_meta: dict[str, Any] | None = None,
    max_files_scan: int = 800,
) -> dict[str, Any]:
    root = Path(repo_path).resolve()
    meta = repo_meta or {}

    lang_counts: Counter[str] = Counter()
    source_file_count = 0
    manifests: list[str] = []
    lockfiles: list[str] = []
    entry_points: list[str] = []
    test_files: list[str] = []
    frontend_dirs: set[str] = set()
    backend_dirs: set[str] = set()
    discovered_routes: list[dict[str, str]] = []
    db_types: set[str] = set()
    readme_excerpt = ""
    top_level_entries: list[str] = []

    if root.is_dir():
        top_level_entries = sorted(
            e.name for e in root.iterdir()
            if e.name not in SKIP_DIRS and not e.name.startswith(".git")
        )[:40]

        for name in ("README.md", "readme.md", "README.txt", "README"):
            rp = root / name
            if rp.is_file():
                try:
                    readme_excerpt = rp.read_text(encoding="utf-8", errors="replace")[:1500].strip()
                except OSError:
                    pass
                break

        scanned = 0
        for dirpath, dirs, files in os.walk(root, followlinks=False):
            dp = Path(dirpath)
            rel_dir = dp.relative_to(root).as_posix()
            dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS and not (dp / d).is_symlink())

            low_dir = rel_dir.lower()
            if any(k in low_dir.split("/") for k in ("frontend", "client", "web", "ui", "components", "pages", "app")):
                if (dp / "package.json").exists() or any(f.endswith((".tsx", ".jsx", ".html")) for f in files):
                    frontend_dirs.add(rel_dir if rel_dir != "." else "/")
            if any(k in low_dir.split("/") for k in ("backend", "server", "api", "routes", "services")):
                if any(f.endswith((".py", ".js", ".ts")) for f in files):
                    backend_dirs.add(rel_dir if rel_dir != "." else "/")

            for fname in files:
                scanned += 1
                if scanned > max_files_scan:
                    break
                fp = dp / fname
                rel = fp.relative_to(root).as_posix()
                low_name = fname.lower()

                if low_name in ("package.json", "requirements.txt", "pyproject.toml", "pom.xml", "cargo.toml", "go.mod", "gemfile", "composer.json"):
                    manifests.append(rel)
                if low_name in ("package-lock.json", "pnpm-lock.yaml", "yarn.lock", "poetry.lock", "uv.lock"):
                    lockfiles.append(rel)
                if low_name in ("main.py", "app.py", "server.py", "server.js", "index.js", "app.js", "index.html", "next.config.js", "next.config.ts", "next.config.mjs", "vite.config.ts", "vite.config.js"):
                    entry_points.append(rel)
                if "test" in low_name or "spec" in low_name or "/tests/" in f"/{rel.lower()}/" or "/__tests__/" in f"/{rel.lower()}/":
                    if fp.suffix.lower() in (".py", ".js", ".ts", ".jsx", ".tsx"):
                        test_files.append(rel)

                ext = fp.suffix.lower()
                if ext in EXT_TO_LANG:
                    lang_counts[EXT_TO_LANG[ext]] += 1
                    source_file_count += 1

                # Lightweight manifest / route / DB detection (read-only, size-bounded)
                if fp.stat().st_size <= 256 * 1024 and (
                    ext in (".py", ".js", ".ts", ".json", ".toml") or low_name == "requirements.txt"
                ):
                    try:
                        txt = fp.read_text(encoding="utf-8", errors="ignore")
                    except OSError:
                        continue
                    low_txt = txt.lower()
                    if low_name in ("package.json", "requirements.txt", "pyproject.toml"):
                        for needle, label in DB_INDICATORS.items():
                            if re.search(rf"\b{re.escape(needle)}\b", low_txt):
                                db_types.add(label)
                    if ext == ".py" and len(discovered_routes) < 60:
                        for m in FASTAPI_ROUTE_RE.finditer(txt):
                            discovered_routes.append({"method": m.group(1).upper(), "path": m.group(2), "file": rel, "source": "static_ast"})
                    elif ext in (".js", ".ts") and len(discovered_routes) < 60:
                        for m in EXPRESS_ROUTE_RE.finditer(txt):
                            discovered_routes.append({"method": m.group(1).upper(), "path": m.group(2), "file": rel, "source": "static_ast"})
            if scanned > max_files_scan:
                break

    # Deduplicate routes
    seen_r = set()
    unique_routes = []
    for r in discovered_routes:
        key = (r["method"], r["path"])
        if key not in seen_r:
            seen_r.add(key)
            unique_routes.append(r)

    # Detect runnable runtime config
    detected_frameworks: list[str] = []
    project_config: dict[str, Any] | None = None
    execution_support = "unsupported"
    compatibility_note = ""

    # Supplementary framework hints from manifests (detected even if not executable)
    for mp in manifests:
        fp = root / mp
        low = fp.read_text(encoding="utf-8", errors="ignore").lower() if fp.is_file() else ""
        if "fastapi" in low and "FastAPI" not in detected_frameworks:
            detected_frameworks.append("FastAPI")
        if "flask" in low and "Flask" not in detected_frameworks:
            detected_frameworks.append("Flask")
        if "django" in low and "Django" not in detected_frameworks:
            detected_frameworks.append("Django")
        if mp.endswith("package.json"):
            try:
                pkg = json.loads(fp.read_text(encoding="utf-8", errors="ignore"))
                deps = {**pkg.get("dependencies", {}), **pkg.get("devDependencies", {})}
                for k, label in (("next", "Next.js"), ("react", "React"), ("vite", "Vite"), ("express", "Express"), ("vue", "Vue")):
                    if k in deps and label not in detected_frameworks:
                        detected_frameworks.append(label)
            except Exception:
                pass

    try:
        cfg = detect_project(root)
        project_config = cfg.model_dump()
        if cfg.framework in EXECUTABLY_SUPPORTED:
            execution_support = "executably_supported"
            compatibility_note = f"Runtime supported in isolated ResolveQ sandbox ({cfg.framework}, port {cfg.expected_port})."
        else:
            execution_support = "detected_only"
            compatibility_note = f"Detected {cfg.framework}, but automated sandbox execution is not yet supported."
        if cfg.framework == "static-web" and "Static HTML/CSS/JS" not in detected_frameworks:
            detected_frameworks.append("Static HTML/CSS/JS")
        elif cfg.framework == "nodejs" and "Node.js" not in detected_frameworks:
            detected_frameworks.append("Node.js")
    except UnsupportedProjectError as exc:
        execution_support = "unsupported"
        compatibility_note = str(exc)
        if exc.detected not in detected_frameworks:
            detected_frameworks.append(exc.detected)
    except DetectionError as exc:
        execution_support = "unsupported" if not detected_frameworks else "detected_only"
        compatibility_note = str(exc)

    has_frontend = bool(frontend_dirs or any(f in detected_frameworks for f in ("React", "Vite", "Next.js", "Vue", "Static HTML/CSS/JS")))
    has_backend = bool(backend_dirs or any(f in detected_frameworks for f in ("FastAPI", "Flask", "Django", "Express")))

    return {
        "repository_name": meta.get("repository_name") or root.name,
        "repository_owner": meta.get("repository_owner") or "local",
        "repository_identifier": meta.get("repository_identifier") or root.name.lower(),
        "source_url": meta.get("source_url"),
        "branch": meta.get("selected_branch") or meta.get("branch") or "main",
        "latest_commit": meta.get("commit_sha"),
        "commit_count": int(meta.get("commit_count") or len(meta.get("commits") or [])),
        "source_file_count": source_file_count,
        "top_level_entries": top_level_entries,
        "languages": [{"language": k, "files": v} for k, v in lang_counts.most_common(10)],
        "manifests": manifests[:20],
        "lockfiles": lockfiles[:15],
        "entry_points": entry_points[:20],
        "frameworks": detected_frameworks,
        "has_frontend": has_frontend,
        "has_backend": has_backend,
        "frontend_components": sorted(frontend_dirs)[:10],
        "backend_components": sorted(backend_dirs)[:10],
        "database_indicators": sorted(db_types),
        "discovered_routes": unique_routes[:60],
        "test_files": test_files[:30],
        "has_existing_tests": bool(test_files),
        "readme_excerpt": readme_excerpt,
        "execution_support": execution_support,
        "compatibility_note": compatibility_note,
        "project_config": project_config,
    }
