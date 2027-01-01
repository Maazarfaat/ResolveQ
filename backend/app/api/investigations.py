"""ResolveQ API: Investigations CRUD, execution, SSE live stream, evidence & reports."""
from __future__ import annotations

import asyncio
import json
import logging
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Response
from fastapi.responses import HTMLResponse, JSONResponse, Response as RawResponse
from pydantic import BaseModel, Field
from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession
from sse_starlette.sse import EventSourceResponse

from app.config import settings
from app.database import async_session, get_db
from app.models.investigation import (
    AgentExecution,
    ApplicationVersion,
    AuditEvent,
    Conflict,
    Evidence,
    Experiment,
    Finding,
    Hypothesis,
    Investigation,
    InvestigationStatus,
    RecoveryApproval,
    RecoveryCandidate,
    RecoveryResult,
    Repository,
    TestResult,
)
from app.services.auth import (
    Principal,
    ensure_investigation_access,
    execution_queue,
    get_optional_principal,
    rate_limiter,
    require_principal,
)
from app.services.event_bus import event_bus
from app.services.evidence_manager import EvidenceManager
from app.services.git_service import GitService, InvalidRepositoryError, normalize_github_url
from app.services.report_generator import InvestigationReportGenerator
from app.worker.control import RunControl, controls
from app.worker.investigation_pipeline import InvestigationPipeline
from app.worker.repo_analysis_pipeline import RepoAnalysisPipeline

logger = logging.getLogger("resolveq.api.investigations")
router = APIRouter(prefix="/api/investigations", tags=["investigations"])


class CustomProbeInput(BaseModel):
    name: str | None = Field(default=None, max_length=120)
    method: str = Field(default="POST", pattern="^(GET|POST|PUT|PATCH|DELETE|get|post|put|patch|delete)$")
    path: str = Field(..., min_length=1, max_length=200)
    payload: dict[str, Any] | None = None
    query: dict[str, Any] | None = None
    expected_status: int = Field(default=200, ge=100, le=599)
    expected_response: dict[str, Any] | None = None


class CreateInvestigationRequest(BaseModel):
    mode: str = Field(default="report_incident", pattern="^(repo_analysis|report_incident)$")
    repo_slug: str | None = Field(default=None, min_length=1, max_length=300)
    github_url: str | None = Field(default=None, max_length=500)
    branch: str | None = Field(default=None, max_length=120)
    title: str = Field(default="Autonomous Repository Investigation", min_length=2, max_length=200)
    incident_description: str = Field(default="", max_length=4000)
    expected_behavior: str = Field(default="", max_length=4000)
    scenario_type: str = Field(default="custom", max_length=50)
    commit_sha: str | None = None
    auto_evaluate_recovery: bool = True
    profile_id: str | None = Field(default="auto", max_length=80)
    custom_probe: CustomProbeInput | None = None
    additional_regression_probes: list[CustomProbeInput] = Field(default_factory=list, max_length=5)
    max_recovery_candidates: int = Field(default=5, ge=1, le=5)


def _serialize_model(obj: Any) -> dict[str, Any]:
    out = {}
    for col in obj.__table__.columns:
        val = getattr(obj, col.name)
        if isinstance(val, datetime):
            out[col.name] = val.isoformat()
        else:
            out[col.name] = val
    return out


async def _launch_pipeline(investigation_id: str) -> None:
    control = controls.setdefault(investigation_id, RunControl(settings.investigation_timeout))
    acquired = False
    try:
        await execution_queue.acquire()
        acquired = True
        async with async_session() as db:
            inv = await db.get(Investigation, investigation_id)
            if inv and inv.status not in InvestigationStatus.TERMINAL:
                if inv.mode == "repo_analysis":
                    await RepoAnalysisPipeline(db, control=control).run(inv)
                else:
                    await InvestigationPipeline(db, control=control).run(inv)
    except Exception:
        logger.exception("Pipeline task crashed for %s", investigation_id)
    finally:
        if acquired:
            execution_queue.release()
        control.done.set()
        controls.pop(investigation_id, None)


@router.post("", status_code=201)
async def create_investigation(
    payload: CreateInvestigationRequest,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
    principal: Principal = Depends(require_principal),
):
    git = GitService()
    target_input = (payload.github_url or payload.repo_slug or "").strip()
    if not target_input:
        raise HTTPException(status_code=400, detail="Provide a GitHub repository URL or select an approved local repository.")

    # Public mode strictly restricts execution to validated public GitHub repositories,
    # enforces per-user rate limits, and caps concurrent/queued Docker runs.
    if settings.public_mode:
        if not rate_limiter.allow(
            f"create_inv:{principal.user_id}",
            limit=settings.rate_limit_investigations_per_hour,
            window_seconds=3600.0,
        ):
            raise HTTPException(status_code=429, detail="Hourly investigation creation limit reached.")
        if not (payload.github_url or "").strip().lower().startswith("https://github.com/"):
            raise HTTPException(
                status_code=403,
                detail="Public mode accepts only public https://github.com/<owner>/<repo> repositories. Local repositories are disabled.",
            )
        if not execution_queue.try_enqueue():
            raise HTTPException(
                status_code=429,
                detail="Investigation queue is full. Please wait for the active sandbox run to complete.",
            )

    gh_meta: dict[str, str] | None = None
    try:
        source_type, local_path = git.resolve_source_path(target_input)
        if source_type == "github":
            gh_meta = normalize_github_url(target_input)
        elif settings.public_mode:
            execution_queue.cancel_queued()
            raise HTTPException(status_code=403, detail="Local repositories are disabled in public mode.")
    except InvalidRepositoryError as exc:
        if settings.public_mode:
            execution_queue.cancel_queued()
        raise HTTPException(status_code=400, detail=str(exc))

    if payload.mode == "report_incident" and len((payload.incident_description or "").strip()) < 5:
        raise HTTPException(status_code=400, detail="Describe the incident in natural language (at least 5 characters).")

    slug = (
        gh_meta["repository_identifier"].replace("/", "__")
        if gh_meta
        else target_input.replace("demo://", "").strip("/")
    )
    repo = (await db.execute(select(Repository).where(Repository.name == slug))).scalar_one_or_none()
    if not repo:
        repo = Repository(
            name=slug,
            source_type=source_type,
            url_or_path=gh_meta["source_url"] if gh_meta else str(local_path or target_input),
            default_branch=(payload.branch or "main"),
            detected_framework="fastapi" if source_type == "demo_local" else None,
            detected_language="python" if source_type == "demo_local" else None,
        )
        db.add(repo)
        await db.flush()

        if local_path and (local_path / ".git").exists():
            for c in git.list_commits(local_path, max_count=20):
                db.add(ApplicationVersion(
                    repository_id=repo.id,
                    commit_sha=c["commit_sha"],
                    short_sha=c["short_sha"],
                    tag=", ".join(c.get("tags", [])) or None,
                    version_label=(c["tags"][0] if c.get("tags") else c["short_sha"]),
                    commit_message=c["message"],
                    author=c["author"],
                    committed_at=c["committed_at"],
                ))

    custom_spec_dict = None
    if payload.custom_probe is not None or payload.additional_regression_probes:
        from app.services.probe_engine import build_user_probe

        def _sig(p: CustomProbeInput) -> tuple[Any, ...]:
            return (
                p.method.upper(),
                p.path.strip(),
                json.dumps(p.payload or {}, sort_keys=True),
                json.dumps(p.query or {}, sort_keys=True),
                int(p.expected_status),
                json.dumps(p.expected_response or {}, sort_keys=True),
            )

        try:
            probes_list = []
            seen_sigs: set[tuple[Any, ...]] = set()
            if payload.custom_probe is not None:
                seen_sigs.add(_sig(payload.custom_probe))
                spec = build_user_probe(
                    method=payload.custom_probe.method,
                    path=payload.custom_probe.path,
                    payload=payload.custom_probe.payload,
                    query=payload.custom_probe.query,
                    expected_status=payload.custom_probe.expected_status,
                    expected_response=payload.custom_probe.expected_response,
                    role="reproduction",
                    name=payload.custom_probe.name or "User-Specified Reproduction Probe",
                )
                probes_list.append(spec.model_dump(mode="json"))
            reg_idx = 0
            for rp in payload.additional_regression_probes:
                sig = _sig(rp)
                # Prevent duplicate checks from artificially inflating independent regression coverage!
                if sig in seen_sigs:
                    continue
                seen_sigs.add(sig)
                reg_idx += 1
                r_spec = build_user_probe(
                    method=rp.method,
                    path=rp.path,
                    payload=rp.payload,
                    query=rp.query,
                    expected_status=rp.expected_status,
                    expected_response=rp.expected_response,
                    role="regression",
                    name=(rp.name or "").strip() or f"User Regression Check {reg_idx}",
                )
                r_spec.probe_id = f"user_reg_probe_{reg_idx}"
                probes_list.append(r_spec.model_dump(mode="json"))
            custom_spec_dict = probes_list[0] if len(probes_list) == 1 and not payload.additional_regression_probes else {"probes": probes_list}
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"Invalid custom probe specification: {exc}")

    inv_title = (payload.title or "").strip()
    if inv_title == "Autonomous Repository Investigation" and gh_meta:
        inv_title = f"Analyze {gh_meta['repository_owner']}/{gh_meta['repository_name']}"

    inc_desc = (payload.incident_description or "").strip() or (
        "Autonomous repository analysis: inspect architecture, launch in isolated sandbox, discover routes/UI, and run functional tests."
        if payload.mode == "repo_analysis" else ""
    )
    # CRITICAL: Never substitute Mode A's generic "Application builds, loads cleanly..." default in Mode B!
    # Mode B preserves blank expected_behavior so autonomous planner extracts expectations from the incident
    # description or requests explicit clarification with honest provenance.
    exp_beh = (payload.expected_behavior or "").strip()
    if payload.mode == "repo_analysis" and not exp_beh:
        exp_beh = "Application builds, loads cleanly, and passes discovered functional & API checks without unhandled errors."

    inv = Investigation(
        repository_id=repo.id,
        repo_slug=slug,
        title=inv_title,
        incident_description=inc_desc,
        expected_behavior=exp_beh,
        scenario_type=payload.scenario_type,
        mode=payload.mode,
        source_url=gh_meta["source_url"] if gh_meta else (str(local_path) if local_path else None),
        repository_identifier=gh_meta["repository_identifier"] if gh_meta else slug,
        repository_owner=gh_meta["repository_owner"] if gh_meta else "local",
        repository_name=gh_meta["repository_name"] if gh_meta else slug,
        selected_branch=(payload.branch or "").strip() or None,
        branch=(payload.branch or "").strip() or "main",
        status=InvestigationStatus.QUEUED,
        current_commit_sha=payload.commit_sha,
        ai_provider=settings.ai_provider,
        ai_model=settings.ai_model,
        auto_evaluate_recovery=payload.auto_evaluate_recovery if payload.mode == "report_incident" else False,
        profile_id=payload.profile_id if payload.profile_id not in ("auto", "") else None,
        custom_probe_spec=custom_spec_dict,
        max_recovery_candidates=payload.max_recovery_candidates,
        owner_id=principal.user_id if settings.public_mode else None,
        progress={k: "pending" for k in (
            ("clone", "inspect", "static", "sandbox", "discovery", "functional_tests", "findings")
            if payload.mode == "repo_analysis"
            else ("sandbox", "reproduction", "hypotheses", "experiments", "verification", "recovery_eval")
        )},
    )
    db.add(inv)
    await db.commit()
    await db.refresh(inv)

    controls[inv.id] = RunControl(settings.investigation_timeout)
    background_tasks.add_task(_launch_pipeline, inv.id)
    return _serialize_model(inv)


@router.get("")
async def list_investigations(
    limit: int = 50,
    offset: int = 0,
    db: AsyncSession = Depends(get_db),
    principal: Principal = Depends(require_principal),
):
    stmt = select(Investigation)
    if settings.public_mode and not principal.is_admin:
        from app.services.auth import _showcase_allowlist
        allow = _showcase_allowlist()
        if allow:
            stmt = stmt.where((Investigation.owner_id == principal.user_id) | (Investigation.id.in_(allow)))
        else:
            stmt = stmt.where(Investigation.owner_id == principal.user_id)
    rows = (
        await db.execute(stmt.order_by(desc(Investigation.created_at)).offset(offset).limit(limit))
    ).scalars().all()
    return {"investigations": [_serialize_model(r) for r in rows], "total": len(rows)}


async def _load_bundle(investigation_id: str, db: AsyncSession) -> dict[str, Any]:
    inv = await db.get(Investigation, investigation_id)
    if not inv:
        raise HTTPException(status_code=404, detail="Investigation not found")

    agents = (await db.execute(select(AgentExecution).where(AgentExecution.investigation_id == investigation_id).order_by(AgentExecution.created_at))).scalars().all()
    hypotheses = (await db.execute(select(Hypothesis).where(Hypothesis.investigation_id == investigation_id).order_by(Hypothesis.code))).scalars().all()
    experiments = (await db.execute(select(Experiment).where(Experiment.investigation_id == investigation_id).order_by(Experiment.created_at))).scalars().all()
    test_results = (await db.execute(select(TestResult).where(TestResult.investigation_id == investigation_id).order_by(TestResult.created_at))).scalars().all()
    evidence = (await db.execute(select(Evidence).where(Evidence.investigation_id == investigation_id).order_by(Evidence.created_at))).scalars().all()
    conflicts = (await db.execute(select(Conflict).where(Conflict.investigation_id == investigation_id).order_by(Conflict.created_at))).scalars().all()
    candidates = (await db.execute(select(RecoveryCandidate).where(RecoveryCandidate.investigation_id == investigation_id).order_by(desc(RecoveryCandidate.created_at)))).scalars().all()
    approvals = (await db.execute(select(RecoveryApproval).where(RecoveryApproval.investigation_id == investigation_id).order_by(desc(RecoveryApproval.decided_at)))).scalars().all()
    recovery_results = (await db.execute(select(RecoveryResult).where(RecoveryResult.investigation_id == investigation_id).order_by(desc(RecoveryResult.executed_at)))).scalars().all()
    audit_events = (await db.execute(select(AuditEvent).where(AuditEvent.investigation_id == investigation_id).order_by(AuditEvent.timestamp))).scalars().all()
    findings = (await db.execute(select(Finding).where(Finding.investigation_id == investigation_id).order_by(desc(Finding.created_at)))).scalars().all()

    from app.services.hypothesis_engine import build_evidence_matrix
    from app.services.report_insights import (
        build_api_visual_comparisons,
        build_source_code_evidence,
        ground_ai_explanations,
        group_findings_into_defects,
        separate_investigation_and_recovery_metrics,
    )

    ev_mgr = EvidenceManager(db)
    ev_out = []
    for e in evidence:
        d = _serialize_model(e)
        d["integrity"] = ev_mgr.verify_row(e)
        ev_out.append(d)

    # Phase 6E: Separated timing breakdown (never conflates approval waiting with active execution!)
    now = datetime.now(timezone.utc)
    def _aware(dt: datetime | None) -> datetime | None:
        if dt is None:
            return None
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)

    st = _aware(inv.started_at)
    fin = _aware(inv.finished_at)
    wst = _aware(inv.approval_wait_started_at)

    ai_ms = inv.ai_inference_duration_ms
    if ai_ms is None:
        ai_ms = round(sum((a.duration_ms or 0.0) for a in agents if a.used_real_llm), 1)

    active_ms = inv.active_duration_ms
    if active_ms is None and st and fin:
        active_ms = round(max(0.0, (fin - st).total_seconds() * 1000.0), 1)

    wait_ms = inv.approval_wait_duration_ms
    if wait_ms is None and wst is not None:
        end_wait = fin if (fin and inv.status in InvestigationStatus.TERMINAL) else now
        wait_ms = round(max(0.0, (end_wait - wst).total_seconds() * 1000.0), 1)

    total_ms = None
    if st:
        total_ms = round(max(0.0, ((fin or now) - st).total_seconds() * 1000.0), 1)

    timing_breakdown = {
        "active_duration_ms": active_ms,
        "ai_inference_duration_ms": ai_ms,
        "approval_wait_duration_ms": wait_ms or 0.0,
        "recovery_verify_duration_ms": inv.recovery_verify_duration_ms or 0.0,
        "total_elapsed_ms": total_ms,
        "is_awaiting_approval": inv.status == InvestigationStatus.AWAITING_APPROVAL,
    }

    evidence_matrix = build_evidence_matrix(hypotheses, test_results)
    # Phase 7F: Explicitly flag legacy Phase 5 investigations lacking cell-level matrix rows
    evidence_matrix["is_legacy_matrix"] = bool(hypotheses) and all(
        not (h.evidence_matrix_row or {}) for h in hypotheses
    )

    # Phase 7B: Full chronological Git history for interactive recovery timeline
    repository_commits: list[dict[str, Any]] = []
    try:
        git = GitService()
        _, src_path = git.resolve_source_path(inv.repo_slug)
        if src_path and (src_path / ".git").exists():
            repository_commits = git.list_commits(src_path, max_count=20)
    except Exception:
        repository_commits = []

    # Load persisted autonomous test plan & provenance when available
    test_plan: dict[str, Any] | None = None
    tp_ev = next((e for e in reversed(evidence) if e.kind == "autonomous_test_plan"), None)
    if tp_ev is not None:
        try:
            raw_tp = ev_mgr.read_verified_bytes(tp_ev)
            test_plan = json.loads(raw_tp.decode("utf-8"))
        except Exception:
            test_plan = None

    # Load verified execution stage timings (read-only) when stored
    stage_timings: dict[str, Any] | None = None
    st_ev = next(
        (e for e in reversed(evidence) if e.kind == "stage_timings" or (e.rel_path or "").endswith("stage_timings.json")),
        None,
    )
    if st_ev is not None:
        try:
            raw_st = ev_mgr.read_verified_bytes(st_ev)
            parsed_st = json.loads(raw_st.decode("utf-8"))
            if isinstance(parsed_st, dict):
                stage_timings = parsed_st
        except Exception:
            stage_timings = None

    # Isolated per-investigation managed deployment state (read-only inspection)
    managed_deployment: dict[str, Any] | None = None
    try:
        git = GitService()
        dep_path = git.get_managed_deploy_path(inv.repo_slug, investigation_id=inv.id)
        if dep_path.exists() and (dep_path / ".git").exists():
            managed_deployment = {
                "folder": dep_path.name,
                "exists": True,
                "head_commit": git.get_head_commit(dep_path),
                "isolated": True,
            }
        else:
            managed_deployment = {
                "folder": dep_path.name,
                "exists": False,
                "head_commit": None,
                "isolated": True,
            }
    except Exception:
        managed_deployment = None

    inv_ser = _serialize_model(inv)
    agents_ser = [_serialize_model(a) for a in agents]
    hyps_ser = [_serialize_model(h) for h in hypotheses]
    tests_ser = [_serialize_model(t) for t in test_results]
    conflicts_ser = [_serialize_model(c) for c in conflicts]
    cands_ser = [_serialize_model(rc) for rc in candidates]
    apprs_ser = [_serialize_model(ra) for ra in approvals]
    recs_ser = [_serialize_model(rr) for rr in recovery_results]
    audit_ser = [_serialize_model(ae) for ae in audit_events]
    findings_ser = [_serialize_model(f) for f in findings]

    defect_summary = group_findings_into_defects(findings_ser, commit_sha=inv.current_commit_sha)
    api_comparisons = build_api_visual_comparisons(
        test_results=tests_ser,
        candidates=cands_ser,
        recovery_results=recs_ser,
    )
    source_evidence = build_source_code_evidence(
        inv=inv_ser,
        defect_groups=defect_summary["unique_defects"],
        candidates=cands_ser,
        recovery_results=recs_ser,
    )
    req_cov = (inv_ser.get("verification_audit") or {}).get("requirement_coverage") or {}
    ai_grounding = ground_ai_explanations(
        inv=inv_ser,
        agents=agents_ser,
        hypotheses=hyps_ser,
        defect_groups=defect_summary["unique_defects"],
        api_comparisons=api_comparisons,
        req_cov=req_cov,
        recovery_results=recs_ser,
    )
    phase_metrics = separate_investigation_and_recovery_metrics(
        inv=inv_ser,
        tests=tests_ser,
        defect_summary=defect_summary,
        evidence=ev_out,
        recovery_results=recs_ser,
        approvals=apprs_ser,
    )

    return {
        "investigation": inv_ser,
        "agents": agents_ser,
        "hypotheses": hyps_ser,
        "experiments": [_serialize_model(ex) for ex in experiments],
        "test_results": tests_ser,
        "evidence": ev_out,
        "conflicts": conflicts_ser,
        "recovery_candidates": cands_ser,
        "recovery_approvals": apprs_ser,
        "recovery_results": recs_ser,
        "audit_events": audit_ser,
        "findings": findings_ser,
        "evidence_matrix": evidence_matrix,
        "timing_breakdown": timing_breakdown,
        "stage_timings": stage_timings,
        "repository_commits": repository_commits,
        "test_plan": test_plan,
        "managed_deployment": managed_deployment,
        "insights": {
            "defect_summary": defect_summary,
            "api_comparisons": api_comparisons,
            "source_evidence": source_evidence,
            "ai_grounding": ai_grounding,
            "phase_metrics": phase_metrics,
        },
    }


class ClarifyInvestigationRequest(BaseModel):
    expected_result: str = Field(..., min_length=3, max_length=2000)
    selected_method: str | None = Field(default=None, max_length=12)
    selected_path: str | None = Field(default=None, max_length=200)
    additional_context: str | None = Field(default=None, max_length=1500)


@router.post("/{investigation_id}/clarify", status_code=201)
async def clarify_investigation(
    investigation_id: str,
    payload: ClarifyInvestigationRequest,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
    principal: Principal = Depends(require_principal),
):
    """Continue a NEEDS_CLARIFICATION investigation by launching a fresh linked run
    (preserving the original investigation and evidence intact)."""
    orig = await db.get(Investigation, investigation_id)
    if not orig:
        raise HTTPException(status_code=404, detail="Investigation not found")
    ensure_investigation_access(orig, principal)
    if settings.public_mode and not execution_queue.try_enqueue():
        raise HTTPException(status_code=429, detail="Investigation queue is full. Please wait.")

    op_clause = ""
    if payload.selected_path:
        m = (payload.selected_method or "POST").upper()
        op_clause = f" Affected operation: {m} {payload.selected_path.strip()}."
    extra = f" Additional details: {payload.additional_context.strip()}" if (payload.additional_context or "").strip() else ""
    enriched_inc = f"{orig.incident_description.strip()}{op_clause}{extra}".strip()

    new_inv = Investigation(
        repository_id=orig.repository_id,
        repo_slug=orig.repo_slug,
        title=f"{orig.title} (clarified)"[:200],
        incident_description=enriched_inc,
        expected_behavior=payload.expected_result.strip(),
        scenario_type=orig.scenario_type,
        mode="report_incident",
        source_url=orig.source_url,
        repository_identifier=orig.repository_identifier,
        repository_owner=orig.repository_owner,
        repository_name=orig.repository_name,
        selected_branch=orig.selected_branch,
        branch=orig.branch,
        status=InvestigationStatus.QUEUED,
        current_commit_sha=orig.current_commit_sha,
        ai_provider=settings.ai_provider,
        ai_model=settings.ai_model,
        auto_evaluate_recovery=orig.auto_evaluate_recovery,
        profile_id=orig.profile_id,
        max_recovery_candidates=orig.max_recovery_candidates,
        owner_id=principal.user_id if settings.public_mode else orig.owner_id,
        progress={k: "pending" for k in ("sandbox", "reproduction", "hypotheses", "experiments", "verification", "recovery_eval")},
    )
    db.add(new_inv)
    await db.commit()
    await db.refresh(new_inv)

    controls[new_inv.id] = RunControl(settings.investigation_timeout)
    background_tasks.add_task(_launch_pipeline, new_inv.id)
    return _serialize_model(new_inv)


@router.get("/{investigation_id}")
async def get_investigation(
    investigation_id: str,
    db: AsyncSession = Depends(get_db),
    principal: Principal | None = Depends(get_optional_principal),
):
    inv = await db.get(Investigation, investigation_id)
    if not inv:
        raise HTTPException(status_code=404, detail="Investigation not found")
    ensure_investigation_access(inv, principal, allow_showcase_read=True)
    return await _load_bundle(investigation_id, db)


@router.get("/{investigation_id}/events")
async def stream_events(
    investigation_id: str,
    db: AsyncSession = Depends(get_db),
    principal: Principal = Depends(require_principal),
):
    inv = await db.get(Investigation, investigation_id)
    if not inv:
        raise HTTPException(status_code=404, detail="Investigation not found")
    ensure_investigation_access(inv, principal)
    return EventSourceResponse(event_bus.subscribe(investigation_id))


@router.post("/{investigation_id}/cancel")
async def cancel_investigation(
    investigation_id: str,
    db: AsyncSession = Depends(get_db),
    principal: Principal = Depends(require_principal),
):
    inv = await db.get(Investigation, investigation_id)
    if not inv:
        raise HTTPException(status_code=404, detail="Investigation not found")
    ensure_investigation_access(inv, principal)
    if inv.status in InvestigationStatus.TERMINAL:
        return _serialize_model(inv)
    inv.cancellation_requested = True
    await db.commit()
    ctrl = controls.get(investigation_id)
    if ctrl:
        ctrl.cancel()
        try:
            await asyncio.wait_for(ctrl.done.wait(), timeout=5.0)
        except asyncio.TimeoutError:
            pass
    else:
        inv.status = InvestigationStatus.CANCELLED
        inv.finished_at = datetime.now(timezone.utc)
        await db.commit()
    await db.refresh(inv)
    return _serialize_model(inv)


@router.get("/{investigation_id}/findings")
async def list_findings(
    investigation_id: str,
    db: AsyncSession = Depends(get_db),
    principal: Principal | None = Depends(get_optional_principal),
):
    inv = await db.get(Investigation, investigation_id)
    if not inv:
        raise HTTPException(status_code=404, detail="Investigation not found")
    ensure_investigation_access(inv, principal, allow_showcase_read=True)
    rows = (
        await db.execute(
            select(Finding).where(Finding.investigation_id == investigation_id).order_by(desc(Finding.created_at))
        )
    ).scalars().all()
    return {"investigation_id": investigation_id, "findings": [_serialize_model(r) for r in rows], "total": len(rows)}


@router.get("/{investigation_id}/evidence")
async def list_evidence(
    investigation_id: str,
    db: AsyncSession = Depends(get_db),
    principal: Principal | None = Depends(get_optional_principal),
):
    inv = await db.get(Investigation, investigation_id)
    if not inv:
        raise HTTPException(status_code=404, detail="Investigation not found")
    ensure_investigation_access(inv, principal, allow_showcase_read=True)
    bundle = await _load_bundle(investigation_id, db)
    return {"investigation_id": investigation_id, "evidence": bundle["evidence"]}


@router.get("/{investigation_id}/evidence/{evidence_id}")
async def download_evidence(
    investigation_id: str,
    evidence_id: str,
    db: AsyncSession = Depends(get_db),
    principal: Principal | None = Depends(get_optional_principal),
):
    inv = await db.get(Investigation, investigation_id)
    if not inv:
        raise HTTPException(status_code=404, detail="Investigation not found")
    ensure_investigation_access(inv, principal, allow_showcase_read=True)
    row = await db.get(Evidence, evidence_id)
    if not row or row.investigation_id != investigation_id:
        raise HTTPException(status_code=404, detail="Evidence item not found")
    ev_mgr = EvidenceManager(db)
    check = ev_mgr.verify_row(row)
    if not check["valid"]:
        raise HTTPException(status_code=410, detail=f"Evidence integrity failed: {check['reason']}")
    raw = ev_mgr.read_verified_bytes(row)
    return RawResponse(
        content=raw,
        media_type=row.media_type,
        headers={
            "X-ResolveQ-SHA256": row.sha256,
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.get("/{investigation_id}/report")
async def get_report_json(
    investigation_id: str,
    download: bool = False,
    db: AsyncSession = Depends(get_db),
    principal: Principal | None = Depends(get_optional_principal),
):
    inv = await db.get(Investigation, investigation_id)
    if not inv:
        raise HTTPException(status_code=404, detail="Investigation not found")
    ensure_investigation_access(inv, principal, allow_showcase_read=True)
    bundle = await _load_bundle(investigation_id, db)
    report = InvestigationReportGenerator.generate_json(bundle)
    headers = {}
    if download:
        headers["Content-Disposition"] = f'attachment; filename="resolveq-report-{investigation_id[:8]}.json"'
    return JSONResponse(content=report, headers=headers)


@router.get("/{investigation_id}/report/html", response_class=HTMLResponse)
async def get_report_html(
    investigation_id: str,
    download: bool = False,
    print_mode: bool = False,
    include_screenshots: bool = False,
    db: AsyncSession = Depends(get_db),
    principal: Principal | None = Depends(get_optional_principal),
):
    inv = await db.get(Investigation, investigation_id)
    if not inv:
        raise HTTPException(status_code=404, detail="Investigation not found")
    ensure_investigation_access(inv, principal, allow_showcase_read=True)
    bundle = await _load_bundle(investigation_id, db)
    report = InvestigationReportGenerator.generate_json(bundle)
    html_text = InvestigationReportGenerator.generate_html(
        report,
        auto_print=print_mode,
        include_screenshots=include_screenshots,
    )
    headers = {}
    if download:
        headers["Content-Disposition"] = f'attachment; filename="resolveq-report-{investigation_id[:8]}.html"'
    return HTMLResponse(content=html_text, headers=headers)
