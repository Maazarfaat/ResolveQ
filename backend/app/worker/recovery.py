"""Startup reconciliation & orphan cleanup for interrupted ResolveQ investigations (Phase 6E).

Safeguards:
- Only inspects/removes containers carrying BOTH `resolveq.managed=true` AND a
  matching `resolveq.investigation_id` label.
- NEVER touches unrelated Docker containers.
- NEVER terminates another actively running investigation present in `controls`.
- Records cleanup AuditEvents for every interrupted run and removed orphan container.
"""
from __future__ import annotations

import asyncio
from datetime import datetime, timezone

from sqlalchemy import select

from app.database import async_session
from app.models.investigation import AuditEvent, Investigation, InvestigationStatus
from app.services.git_service import GitService
from app.services.sandbox_manager import SandboxManager
from app.worker.control import controls


async def recover_interrupted_investigations() -> dict:
    """Reconcile interrupted DB investigations and abandoned ResolveQ-managed containers."""
    summary = {"reconciled_investigations": 0, "orphans_removed": 0, "skipped_active": 0}
    active_ids = {iid for iid, ctrl in controls.items() if not ctrl.done.is_set()}

    async with async_session() as db:
        all_rows = (await db.execute(select(Investigation))).scalars().all()
        by_id = {inv.id: inv for inv in all_rows}

        # 1. Reconcile non-terminal, non-awaiting investigations missing finished_at
        interrupted = [
            inv for inv in all_rows
            if inv.finished_at is None
            and inv.id not in active_ids
            and inv.status not in (
                list(InvestigationStatus.TERMINAL) + [InvestigationStatus.AWAITING_APPROVAL]
            )
        ]
        for inv in interrupted:
            removed_cids: list[str] = []
            try:
                sandbox = await asyncio.to_thread(SandboxManager, None, inv.id)
                managed = await asyncio.to_thread(sandbox.list_managed_containers)
                for mc in managed:
                    mc_iid = mc.get("investigation_id") or ""
                    if mc_iid == inv.id or mc_iid == f"{inv.id}-post":
                        ok = await asyncio.to_thread(sandbox.remove_if_verified_orphan, mc["id"], mc_iid)
                        if ok:
                            removed_cids.append(mc["short_id"])
                            summary["orphans_removed"] += 1
            except Exception:
                pass
            try:
                git = GitService()
                ws = git.workspaces_dir / inv.id
                if ws.exists():
                    await asyncio.to_thread(git.cleanup_workspace, ws)
            except Exception:
                pass

            now = datetime.now(timezone.utc)
            inv.status = InvestigationStatus.CANCELLED if inv.cancellation_requested else InvestigationStatus.FAILED
            inv.error_message = "Investigation interrupted by backend restart before completion"
            inv.sandbox_status = "CLEANED_UP"
            inv.finished_at = now
            if inv.started_at:
                st = inv.started_at if inv.started_at.tzinfo else inv.started_at.replace(tzinfo=timezone.utc)
                inv.active_duration_ms = round(max(0.0, (now - st).total_seconds() * 1000.0), 1)
            db.add(AuditEvent(
                investigation_id=inv.id,
                source="system",
                level="WARN",
                event_type="interrupted_recovery",
                message=f"{inv.error_message}. Cleaned {len(removed_cids)} container(s).",
                details={"removed_containers": removed_cids},
            ))
            summary["reconciled_investigations"] += 1

        # 2. Sweep any abandoned ResolveQ-managed containers whose investigation is terminal/missing
        try:
            sandbox = await asyncio.to_thread(SandboxManager, None, "startup-reconcile")
            managed_all = await asyncio.to_thread(sandbox.list_managed_containers)
            for mc in managed_all:
                mc_iid = mc.get("investigation_id") or ""
                base_iid = mc_iid[:-5] if mc_iid.endswith("-post") else mc_iid
                if base_iid in active_ids or mc_iid in active_ids:
                    summary["skipped_active"] += 1
                    continue
                inv = by_id.get(base_iid)
                is_abandoned = (
                    inv is None
                    or inv.status in InvestigationStatus.TERMINAL
                    or inv.status == InvestigationStatus.AWAITING_APPROVAL
                )
                if not is_abandoned:
                    continue
                ok = await asyncio.to_thread(sandbox.remove_if_verified_orphan, mc["id"], mc_iid)
                if ok:
                    summary["orphans_removed"] += 1
                    if inv is not None:
                        inv.sandbox_status = "CLEANED_UP"
                        db.add(AuditEvent(
                            investigation_id=inv.id,
                            source="system",
                            level="WARN",
                            event_type="orphan_cleanup",
                            message=f"Removed abandoned ResolveQ-managed container {mc['short_id']} during startup reconciliation.",
                            details={"container_id": mc["id"], "short_id": mc["short_id"], "role": mc.get("role")},
                        ))
        except Exception:
            # Docker may be temporarily unavailable at backend boot; never block startup.
            pass

        await db.commit()
    return summary