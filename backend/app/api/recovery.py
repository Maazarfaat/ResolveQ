"""ResolveQ API: Recovery approval, rejection, and verified rollback execution."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.investigations import _serialize_model
from app.database import get_db
from app.models.investigation import (
    Investigation,
    RecoveryCandidate,
)
from app.services.auth import Principal, require_admin
from app.services.rollback_engine import (
    execute_verified_rollback,
    record_approval_decision,
)

router = APIRouter(prefix="/api/investigations/{investigation_id}/recovery", tags=["recovery"])


class ApprovalRequest(BaseModel):
    candidate_id: str | None = None
    approver_name: str = Field(default="human-operator", min_length=1, max_length=120)
    comment: str | None = Field(default=None, max_length=1000)


async def _get_candidate(db: AsyncSession, investigation_id: str, candidate_id: str | None) -> RecoveryCandidate:
    if candidate_id:
        cand = await db.get(RecoveryCandidate, candidate_id)
        if not cand or cand.investigation_id != investigation_id:
            raise HTTPException(status_code=404, detail="Recovery candidate not found")
        return cand
    cand = (
        await db.execute(
            select(RecoveryCandidate)
            .where(RecoveryCandidate.investigation_id == investigation_id)
            .order_by(desc(RecoveryCandidate.created_at))
        )
    ).scalars().first()
    if not cand:
        raise HTTPException(status_code=404, detail="No recovery candidate exists for this investigation")
    return cand


@router.post("/approve")
async def approve_recovery(
    investigation_id: str,
    payload: ApprovalRequest,
    db: AsyncSession = Depends(get_db),
    principal: Principal = Depends(require_admin),
):
    inv = await db.get(Investigation, investigation_id)
    if not inv:
        raise HTTPException(status_code=404, detail="Investigation not found")
    cand = await _get_candidate(db, investigation_id, payload.candidate_id)
    try:
        approval = await record_approval_decision(
            db,
            investigation=inv,
            candidate=cand,
            decision="APPROVED",
            approver_name=principal.username if principal.user_id != "local-operator" else payload.approver_name,
            comment=payload.comment,
        )
        await db.commit()
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    return {"approval": _serialize_model(approval), "candidate": _serialize_model(cand), "investigation": _serialize_model(inv)}


@router.post("/reject")
async def reject_recovery(
    investigation_id: str,
    payload: ApprovalRequest,
    db: AsyncSession = Depends(get_db),
    principal: Principal = Depends(require_admin),
):
    inv = await db.get(Investigation, investigation_id)
    if not inv:
        raise HTTPException(status_code=404, detail="Investigation not found")
    cand = await _get_candidate(db, investigation_id, payload.candidate_id)
    try:
        approval = await record_approval_decision(
            db,
            investigation=inv,
            candidate=cand,
            decision="REJECTED",
            approver_name=principal.username if principal.user_id != "local-operator" else payload.approver_name,
            comment=payload.comment,
        )
        await db.commit()
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    return {"approval": _serialize_model(approval), "candidate": _serialize_model(cand), "investigation": _serialize_model(inv)}


@router.post("/execute")
async def execute_recovery(
    investigation_id: str,
    payload: ApprovalRequest,
    db: AsyncSession = Depends(get_db),
    principal: Principal = Depends(require_admin),
):
    inv = await db.get(Investigation, investigation_id)
    if not inv:
        raise HTTPException(status_code=404, detail="Investigation not found")
    cand = await _get_candidate(db, investigation_id, payload.candidate_id)
    try:
        result = await execute_verified_rollback(db, investigation=inv, candidate=cand)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    return {
        "recovery_result": _serialize_model(result),
        "candidate": _serialize_model(cand),
        "investigation": _serialize_model(inv),
    }
