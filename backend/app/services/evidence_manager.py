"""Evidence storage & SHA-256 integrity manager for ResolveQ.

Reused and extended from TestQ backend/app/services/evidence_manager.py.
Preserves strict path traversal prevention, size limits, atomic temp writes,
and SHA-256 verification on every read/write.
"""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.models.investigation import Evidence


class EvidenceError(ValueError):
    pass


SAFE_ID = re.compile(r"^[a-zA-Z0-9_-]{1,80}$")
SAFE_FILE = re.compile(r"^[a-zA-Z0-9_.-]{1,120}$")


def compute_sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class EvidenceManager:
    MAX_ARTIFACT_BYTES = 4 * 1024 * 1024

    def __init__(self, db: AsyncSession, root: str | Path | None = None):
        self.db = db
        self.root = Path(root or settings.evidence_dir).resolve()
        self.root.mkdir(parents=True, exist_ok=True)

    def _inv_dir(self, investigation_id: str, phase: str) -> Path:
        if not SAFE_ID.fullmatch(investigation_id) or not SAFE_ID.fullmatch(phase):
            raise EvidenceError("Invalid evidence context identifier")
        path = (self.root / investigation_id / phase).resolve()
        if not path.is_relative_to(self.root):
            raise EvidenceError("Evidence path escapes root directory")
        path.mkdir(parents=True, exist_ok=True)
        return path

    async def store_bytes(
        self,
        investigation_id: str,
        phase: str,
        kind: str,
        title: str,
        source: str,
        filename: str,
        data: bytes,
        media_type: str = "application/json",
        metadata: dict[str, Any] | None = None,
    ) -> Evidence:
        if len(data) > self.MAX_ARTIFACT_BYTES:
            raise EvidenceError("Evidence artifact exceeds size limit")
        if not SAFE_FILE.fullmatch(filename) or ".." in filename:
            raise EvidenceError(f"Invalid evidence filename: {filename}")
        directory = self._inv_dir(investigation_id, phase)
        target = directory / filename
        if target.is_symlink():
            raise EvidenceError("Refusing to write to symlink")
        tmp = target.with_suffix(target.suffix + ".tmp")
        tmp.write_bytes(data)
        tmp.replace(target)

        digest = compute_sha256(target.read_bytes())
        rel_path = target.relative_to(self.root).as_posix()

        existing = (
            await self.db.execute(select(Evidence).where(Evidence.rel_path == rel_path))
        ).scalar_one_or_none()
        if existing:
            existing.size_bytes = len(data)
            existing.sha256 = digest
            existing.title = title
            existing.metadata_json = metadata or {}
            row = existing
        else:
            row = Evidence(
                investigation_id=investigation_id,
                phase=phase,
                kind=kind,
                title=title,
                source=source,
                rel_path=rel_path,
                media_type=media_type,
                size_bytes=len(data),
                sha256=digest,
                metadata_json=metadata or {},
            )
            self.db.add(row)
        await self.db.flush()
        return row

    async def store_json(
        self,
        investigation_id: str,
        phase: str,
        kind: str,
        title: str,
        source: str,
        filename: str,
        payload: Any,
        metadata: dict[str, Any] | None = None,
    ) -> Evidence:
        data = json.dumps(payload, indent=2, ensure_ascii=False, default=str).encode("utf-8")
        return await self.store_bytes(
            investigation_id=investigation_id,
            phase=phase,
            kind=kind,
            title=title,
            source=source,
            filename=filename,
            data=data,
            media_type="application/json",
            metadata=metadata,
        )

    async def store_text(
        self,
        investigation_id: str,
        phase: str,
        kind: str,
        title: str,
        source: str,
        filename: str,
        content: str,
        metadata: dict[str, Any] | None = None,
    ) -> Evidence:
        data = content.encode("utf-8", errors="replace")
        return await self.store_bytes(
            investigation_id=investigation_id,
            phase=phase,
            kind=kind,
            title=title,
            source=source,
            filename=filename,
            data=data,
            media_type="text/plain; charset=utf-8",
            metadata=metadata,
        )

    def verify_row(self, row: Evidence) -> dict[str, Any]:
        target = (self.root / row.rel_path).resolve()
        if not target.is_relative_to(self.root):
            return {"valid": False, "reason": "Path escapes evidence root", "actual_sha256": None}
        if not target.is_file():
            return {"valid": False, "reason": "Evidence file missing on disk", "actual_sha256": None}
        raw = target.read_bytes()
        actual_sha = compute_sha256(raw)
        if len(raw) != row.size_bytes:
            return {"valid": False, "reason": "File size mismatch", "actual_sha256": actual_sha}
        if actual_sha != row.sha256:
            return {"valid": False, "reason": "SHA-256 digest mismatch", "actual_sha256": actual_sha}
        return {"valid": True, "reason": "SHA-256 integrity verified", "actual_sha256": actual_sha}

    def read_verified_bytes(self, row: Evidence) -> bytes:
        check = self.verify_row(row)
        if not check["valid"]:
            raise EvidenceError(check["reason"])
        return (self.root / row.rel_path).read_bytes()

    @staticmethod
    def digest_evidence_set(items: list[Evidence]) -> str:
        joined = "|".join(f"{e.id}:{e.sha256}" for e in sorted(items, key=lambda x: x.id))
        return hashlib.sha256(joined.encode("utf-8")).hexdigest()
