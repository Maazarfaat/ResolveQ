"""Build clean ResolveQ-Source.zip release package + manifest + SHA-256 (Phase 9G).

Strictly excludes:
- node_modules, .venv, __pycache__, dist, .pytest_cache, tsconfig.tsbuildinfo
- .env (keeps .env.example), approved_repos.json, *.db, *.db-wal, *.db-shm
- evidence/, workspaces/, logs/, backups/, release/, .git/
- Generated demo/repos/* & demo/managed_deploy/* (keeps reproducible init_*.py scripts!)
"""
from __future__ import annotations

import hashlib
import json
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RELEASE_DIR = ROOT / "release"
STAGE_ZIP = RELEASE_DIR / "ResolveQ-Source.zip"
MANIFEST_PATH = RELEASE_DIR / "ResolveQ-Source-MANIFEST.json"

EXCLUDE_DIRS = {
    ".venv",
    "venv",
    "node_modules",
    "dist",
    "__pycache__",
    ".pytest_cache",
    ".git",
    "evidence",
    "workspaces",
    "logs",
    "backups",
    "release",
    ".vscode",
    ".idea",
}
EXCLUDE_FILES = {
    ".env",
    "resolveq.db",
    "resolveq.db-wal",
    "resolveq.db-shm",
    "approved_repos.json",
    "tsconfig.tsbuildinfo",
}


def should_include(path: Path) -> bool:
    rel = path.relative_to(ROOT)
    parts = set(rel.parts)
    if parts & EXCLUDE_DIRS:
        return False
    if path.name in EXCLUDE_FILES or path.name.endswith((".pyc", ".pyo", ".log", ".db")):
        return False
    # Exclude runtime-generated git repos & managed_deploy copies; keep init_*.py scripts!
    if len(rel.parts) >= 2 and rel.parts[0] == "demo" and rel.parts[1] in ("repos", "managed_deploy"):
        return False
    return True


def main() -> None:
    RELEASE_DIR.mkdir(parents=True, exist_ok=True)
    files: list[dict] = []
    with zipfile.ZipFile(STAGE_ZIP, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for p in sorted(ROOT.rglob("*")):
            if not p.is_file() or not should_include(p):
                continue
            rel_str = p.relative_to(ROOT).as_posix()
            zf.write(p, f"ResolveQ/{rel_str}")
            files.append({
                "path": f"ResolveQ/{rel_str}",
                "size_bytes": p.stat().st_size,
            })

    zip_bytes = STAGE_ZIP.read_bytes()
    sha256 = hashlib.sha256(zip_bytes).hexdigest()
    manifest = {
        "package": "ResolveQ-Source.zip",
        "version": "1.2.0",
        "file_count": len(files),
        "zip_size_bytes": len(zip_bytes),
        "sha256": sha256,
        "notes": "All 4 demo Git repositories are reproducibly generated via demo/init_demo_repos.py, demo/init_shipping_app.py, demo/init_hotel_app.py, and demo/init_inventory_app.py (non-destructive by default; pass --force to recreate). Live DB, .env, evidence, workspaces, node_modules, .venv, backups, and TestQ are excluded.",
        "files": files,
    }
    MANIFEST_PATH.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print(f"ZIP: {STAGE_ZIP}")
    print(f"FILES: {len(files)} | SIZE: {len(zip_bytes):,} bytes | SHA256: {sha256}")


if __name__ == "__main__":
    main()
