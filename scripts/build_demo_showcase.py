"""Generate sanitized, genuine read-only public showcase reports for Vercel static deployment.

Reads verified ResolveQ investigations from a disposable temp copy of resolveq.db (original
resolveq.db and evidence/ are NEVER modified), redacts local filesystem paths, credentials,
and personal metadata, and writes:
- frontend/public/demo-showcase/manifest.json
- frontend/public/demo-showcase/<slug>/report.html (offline standalone HTML w/ verified PNGs)
- frontend/public/demo-showcase/<slug>/summary.json
"""
from __future__ import annotations

import asyncio
import json
import os
import re
import shutil
import sys
import tempfile
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
OUT_DIR = ROOT / "frontend" / "public" / "demo-showcase"

SHOWCASE_ITEMS = [
    ("db64e6c3-4c9f-4876-be0d-a907b496aed1", "broken-link-recovery", "Broken Link Visual Recovery"),
    ("e191507f-cd67-4904-9a1b-5eaca5431842", "inventory-api-recovery", "Inventory API Business-Logic Recovery"),
    ("0a76ac64-de2c-44e7-a25a-fca087a7c2cd", "game-2048-coverage", "2048 Partial Requirement Coverage"),
    ("23d431f7-9639-458f-8835-efcbfd942bcc", "mozilla-clean-baseline", "Mozilla Site Clean Baseline"),
]

_WIN_PATH_RE = re.compile(r"(?<![A-Za-z0-9])[A-Za-z]:[\\/][^\s\"'`<>,;]+")
_UNIX_PATH_RE = re.compile(r"/(?:Users|home|root|var|etc|tmp)/[^\s\"'<>,;]+")
_SECRET_RE = re.compile(
    r"((?:api[_-]?key|secret|token|password|passwd|authorization|bearer)\s*[:=]\s*['\"]?)([^\s'\",;&]{4,})",
    re.IGNORECASE,
)


def _redact_obj(val: Any) -> Any:
    if isinstance(val, str):
        if val.startswith(("http://", "https://", "data:image/png;base64,")):
            return val
        s = _WIN_PATH_RE.sub("<local-path-redacted>", val)
        s = _UNIX_PATH_RE.sub("<local-path-redacted>", s)
        s = _SECRET_RE.sub(r"\1<redacted>", s)
        s = re.sub(r"MOHAMMED\s+MAAZ\s+ARFAAT", "developer", s, flags=re.IGNORECASE)
        return s
    if isinstance(val, list):
        return [_redact_obj(v) for v in val]
    if isinstance(val, dict):
        return {k: _redact_obj(v) for k, v in val.items() if k not in ("rel_path", "deploy_path")}
    return val


async def main() -> None:
    src_db = ROOT / "resolveq.db"
    tmp_dir = Path(tempfile.mkdtemp(prefix="resolveq-showcase-"))
    tmp_db = tmp_dir / "resolveq.db"
    if src_db.exists():
        shutil.copy2(src_db, tmp_db)

    os.environ["DATABASE_URL"] = f"sqlite+aiosqlite:///{tmp_db.as_posix()}"
    os.environ["EVIDENCE_DIR"] = str((ROOT / "evidence").resolve())
    sys.path.insert(0, str(ROOT / "backend"))

    from app.api.investigations import _load_bundle
    from app.database import async_session, engine, init_db
    from app.services.report_generator import InvestigationReportGenerator

    await init_db()
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    manifest_items: list[dict[str, Any]] = []

    try:
        async with async_session() as db:
            for inv_id, slug, label in SHOWCASE_ITEMS:
                try:
                    bundle = await _load_bundle(inv_id, db)
                except Exception as exc:
                    print(f"[SKIP] {slug} ({inv_id}): {exc}")
                    continue

                report_json = InvestigationReportGenerator.generate_json(bundle)
                html_out = InvestigationReportGenerator.generate_html(
                    report_json, include_screenshots=True
                )
                html_out = re.sub(r"MOHAMMED\s+MAAZ\s+ARFAAT", "developer", html_out, flags=re.IGNORECASE)

                item_dir = OUT_DIR / slug
                item_dir.mkdir(parents=True, exist_ok=True)
                (item_dir / "report.html").write_text(html_out, encoding="utf-8")

                inv = bundle["investigation"]
                insights = bundle.get("insights") or {}
                phase = insights.get("phase_metrics") or {}
                defects = insights.get("defect_summary") or {}
                req_cov = (inv.get("verification_audit") or {}).get("requirement_coverage") or {}

                sanitized_summary = _redact_obj({
                    "slug": slug,
                    "label": label,
                    "investigation_id": inv_id[:8],
                    "title": inv.get("title"),
                    "repository": inv.get("repository_identifier") or inv.get("repo_slug"),
                    "mode": inv.get("mode"),
                    "status": inv.get("status"),
                    "recovery_status": inv.get("recovery_status"),
                    "commit_short": str(inv.get("current_commit_sha") or "")[:10],
                    "diagnosis_summary": (insights.get("ai_grounding") or {}).get("authoritative_diagnosis") or inv.get("diagnosis_summary"),
                    "initial": phase.get("initial") or {},
                    "post_recovery": phase.get("post_recovery"),
                    "unique_defects": [
                        {"defect_id": d.get("defect_id"), "title": d.get("title"), "route": d.get("route"), "severity": d.get("severity")}
                        for d in (defects.get("unique_defects") or [])
                    ],
                    "supporting_finding_count": defects.get("supporting_finding_count", 0),
                    "requirement_coverage": req_cov if req_cov else None,
                    "evidence_total": len(bundle.get("evidence") or []),
                    "evidence_valid": sum(1 for e in (bundle.get("evidence") or []) if (e.get("integrity") or {}).get("valid")),
                    "report_html_url": f"/demo-showcase/{slug}/report.html",
                    "html_size_bytes": len(html_out),
                })

                (item_dir / "summary.json").write_text(json.dumps(sanitized_summary, indent=2), encoding="utf-8")
                manifest_items.append(sanitized_summary)
                print(f"[OK] {slug}: {len(html_out):,} bytes -> {item_dir / 'report.html'}")
    finally:
        await engine.dispose()
        shutil.rmtree(tmp_dir, ignore_errors=True)

    manifest = {
        "showcase_only": True,
        "notice": "Read-only public demonstration containing sanitized, genuine ResolveQ investigation reports. Live sandbox execution is not running on this static showcase.",
        "version": "1.2.0",
        "items": manifest_items,
    }
    (OUT_DIR / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print(f"\nManifest written: {OUT_DIR / 'manifest.json'} ({len(manifest_items)} verified showcase reports)")


if __name__ == "__main__":
    asyncio.run(main())
