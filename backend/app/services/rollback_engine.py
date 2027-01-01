"""Multi-commit Verified Git Rollback Engine for ResolveQ (Phase 5E).

Application-independent: evaluates any validated ProbeSpec regression suite across
up to 5 previous ancestor commits in isolated workspaces & Docker sandboxes.
Prefers the nearest verified safe ancestor. Never modifies source repositories or TestQ.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.models.investigation import (
    AuditEvent,
    Conflict,
    Investigation,
    InvestigationStatus,
    RecoveryApproval,
    RecoveryCandidate,
    RecoveryResult,
    RecoveryStatus,
    TestResult,
)
from app.schemas.common import SandboxConfig
from app.services.build_manager import BuildManager
from app.services.conflict_engine import detect_recovery_conflicts
from app.services.evidence_manager import EvidenceManager
from app.services.git_service import GitService
from app.services.health_checker import HealthChecker
from app.services.probe_engine import (
    ProbeOutcome,
    ProbeSpec,
    ensure_probe_script,
    generic_version_probe,
    run_probe_spec_in_sandbox,
)
from app.services.project_detector import detect_project
from app.services.sandbox_manager import SandboxError, SandboxManager
from app.worker.control import RunControl


def compute_canonical_suite_digest(specs: list[ProbeSpec]) -> str:
    """Bind approval to complete canonical probe specs (method, path, query, payload, status, assertions, role)."""
    canonical = [
        {
            "probe_id": s.probe_id,
            "role": s.role,
            "method": s.method,
            "path": s.path,
            "query": s.query,
            "payload": s.payload,
            "expected_status": s.expected_status,
            "assertions": [a.model_dump(mode="json") for a in s.assertions],
        }
        for s in sorted(specs, key=lambda x: x.probe_id)
    ]
    return hashlib.sha256(json.dumps(canonical, sort_keys=True).encode("utf-8")).hexdigest()


def compute_candidate_digest(
    investigation_id: str,
    candidate_commit_sha: str,
    matrix: list[dict[str, Any]],
) -> str:
    payload = json.dumps(
        {
            "investigation_id": investigation_id,
            "candidate_commit_sha": candidate_commit_sha,
            "matrix": matrix,
        },
        sort_keys=True,
    ).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def build_comparison_matrix(
    before_results: dict[str, dict[str, Any]],
    after_results: dict[str, dict[str, Any]],
    suite_specs: list[ProbeSpec] | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Compare before-and-after results for every probe in the active regression suite."""
    probe_ids = [s.probe_id for s in suite_specs] if suite_specs else sorted(set(before_results) | set(after_results))
    names = {s.probe_id: s.name for s in (suite_specs or [])}
    matrix: list[dict[str, Any]] = []
    new_regressions: list[dict[str, Any]] = []

    for pid in probe_ids:
        b = before_results.get(pid)
        a = after_results.get(pid)
        b_status = b["status"] if b else "N/A"
        a_status = a["status"] if a else "MISSING"
        if b_status == "FAIL" and a_status == "PASS":
            outcome = "FIXED"
        elif b_status == "PASS" and a_status != "PASS":
            outcome = "REGRESSION"
            new_regressions.append({
                "probe_id": pid,
                "name": (a or b or {}).get("name", names.get(pid, pid)),
                "before_status": b_status,
                "after_status": a_status,
                "detail": a.get("actual_summary", "") if a else "Missing result",
            })
        elif a_status == "PASS":
            outcome = "STABLE_PASS"
        elif a_status == "MISSING":
            outcome = "MISSING"
        else:
            outcome = "STILL_FAILING"

        matrix.append({
            "probe_id": pid,
            "name": (a or b or {}).get("name", names.get(pid, pid)),
            "before_status": b_status,
            "after_status": a_status,
            "before_outcome": b.get("outcome") if b else None,
            "after_outcome": a.get("outcome") if a else None,
            "before_summary": b.get("actual_summary", "") if b else "",
            "after_summary": a.get("actual_summary", "") if a else "",
            "before_http": b.get("http_status") if b else None,
            "after_http": a.get("http_status") if a else None,
            "outcome": outcome,
        })
    return matrix, new_regressions


async def _run_specs_in_container(
    sandbox: SandboxManager,
    workspace_path: Path,
    role: str,
    control: RunControl,
    specs: list[ProbeSpec],
    version_path: str = "/version",
) -> tuple[dict[str, dict[str, Any]], bool, str | None, str]:
    def _blocking(fn, *args, **kwargs):
        return asyncio.to_thread(fn, *args, **kwargs)

    config = await _blocking(detect_project, workspace_path)
    image = settings.sandbox_python_image
    if not await _blocking(sandbox.image_exists, image):
        raise SandboxError(f"Missing hardened image {image}")

    info = await _blocking(
        sandbox.create,
        SandboxConfig(
            image=image,
            cpu_limit=settings.docker_cpu_limit,
            memory_limit=settings.docker_memory_limit,
            pids_limit=settings.docker_pids_limit,
            timeout=min(120.0, control.remaining),
        ),
        workspace_path,
        role=role,
    )
    container_id = info["container_id"]
    try:
        builder = BuildManager(sandbox)
        await _blocking(builder.install_dependencies, container_id, config)
        await _blocking(sandbox.restrict_network, container_id)
        exec_id = await _blocking(builder.start_application, container_id, config)
        health = await HealthChecker(max_retries=25, retry_interval=0.5).check_sandbox(
            sandbox, container_id, config.expected_port, control, _blocking, exec_id=exec_id
        )
        version_str = None
        results: dict[str, dict[str, Any]] = {}
        if health.is_healthy:
            await _blocking(ensure_probe_script, sandbox, container_id)
            v_res = await _blocking(
                run_probe_spec_in_sandbox,
                sandbox,
                container_id,
                config.expected_port,
                generic_version_probe(version_path),
            )
            if isinstance(v_res.get("response_body"), dict):
                version_str = v_res["response_body"].get("version")
            for spec in specs:
                control.check()
                results[spec.probe_id] = await _blocking(
                    run_probe_spec_in_sandbox, sandbox, container_id, config.expected_port, spec
                )
        return results, health.is_healthy, version_str, container_id
    finally:
        await _blocking(sandbox.destroy, container_id)


_METADATA_PATHS = {"/health", "/api/health", "/version", "/diagnostics/logs", "/openapi.json", "/docs", "/redoc", "/docs/oauth2-redirect"}


def is_meaningful_regression_probe(spec: ProbeSpec, repro_probe_ids: set[str] | None = None) -> bool:
    """Return True only when a regression probe checks real business/validation behavior,
    never merely HTTP 200 on health, metadata, or an assertion-free GET listing."""
    repro_set = repro_probe_ids or set()
    if spec.role == "health" or spec.probe_id == "health_check" or spec.path in _METADATA_PATHS:
        return False
    if spec.role == "reproduction" or spec.probe_id in repro_set:
        return False
    has_body_assertion = any(a.field != "http_status" for a in (spec.assertions or []))
    expects_error_status = any(int(code) >= 400 for code in (spec.expected_status or []))
    is_validation_tagged = "validation_regression" in (spec.tags or [])
    if spec.method.upper() == "GET" and not has_body_assertion and not expects_error_status and not is_validation_tagged:
        # An assertion-free GET returning HTTP 200 alone cannot prove regression safety.
        return False
    return bool(has_body_assertion or expects_error_status or is_validation_tagged or (spec.method.upper() != "GET" and spec.payload is not None))


def compute_regression_coverage(
    regression_specs: list[ProbeSpec],
    repro_probe_ids: list[str],
    after_results: dict[str, dict[str, Any]],
    *,
    min_independent_checks: int = 1,
) -> tuple[int, list[str]]:
    """Verify candidate ran meaningful, non-metadata independent regression checks beyond health + repro
    and beyond assertion-free GET 200 checks (Phase 6D / Iter 3 / Post-Audit Safety Fix)."""
    repro_set = set(repro_probe_ids)
    independent_passed = 0
    independent_defined = 0
    shallow_get_count = 0
    for spec in regression_specs:
        is_health = spec.role == "health" or spec.probe_id == "health_check" or spec.path in _METADATA_PATHS
        is_repro = spec.role == "reproduction" or spec.probe_id in repro_set
        if is_health or is_repro:
            continue
        if not is_meaningful_regression_probe(spec, repro_set):
            shallow_get_count += 1
            continue
        independent_defined += 1
        if after_results.get(spec.probe_id, {}).get("outcome") == ProbeOutcome.PASS.value:
            independent_passed += 1

    missing: list[str] = []
    if independent_defined < min_independent_checks:
        note = (
            f" ({shallow_get_count} assertion-free GET 200 check(s) excluded as insufficient.)"
            if shallow_get_count > 0 else ""
        )
        missing.append(
            f"At least {min_independent_checks} meaningful non-metadata independent regression check(s) with body assertions or validation/negative expectations "
            f"(health/version/log endpoints and assertion-free GET 200 checks do not count; found {independent_defined} qualifying check(s)).{note}"
        )
    elif independent_passed < min_independent_checks:
        missing.append(
            f"Only {independent_passed}/{independent_defined} relevant independent regression check(s) passed "
            f"(minimum required: {min_independent_checks})."
        )
    return independent_passed, missing


async def find_blocking_conflicts_for_candidate(
    db: AsyncSession,
    *,
    investigation_id: str,
    candidate_id: str | None,
    candidate_commit_sha: str,
) -> list[Conflict]:
    """Return unresolved HIGH/CRITICAL conflicts that block THIS candidate (fail-closed!).

    Rules:
    - Investigation-wide conflicts (scope != 'CANDIDATE') ALWAYS block.
    - Candidate-scoped conflicts with missing/unknown ownership ALWAYS block (fail closed).
    - Candidate-scoped conflicts linked to THIS candidate ID or commit SHA ALWAYS block.
    - Candidate-scoped conflicts explicitly owned by a DIFFERENT verified candidate do NOT block.
    """
    rows = (
        await db.execute(
            select(Conflict).where(
                Conflict.investigation_id == investigation_id,
                Conflict.impact.in_(("HIGH", "CRITICAL")),
                Conflict.resolution_status != "RESOLVED",
            )
        )
    ).scalars().all()
    cand_sha_l = (candidate_commit_sha or "").strip().lower()
    blocking: list[Conflict] = []
    for c in rows:
        scope = (getattr(c, "scope", None) or "INVESTIGATION").upper()
        c_cid = getattr(c, "candidate_id", None)
        c_sha = (getattr(c, "candidate_commit_sha", None) or "").strip().lower()

        if scope != "CANDIDATE":
            # Investigation-wide or legacy/unknown scope -> fail closed!
            blocking.append(c)
            continue

        if not c_cid and not c_sha:
            # Unknown or ambiguous candidate ownership -> fail closed!
            blocking.append(c)
            continue

        matches_id = bool(candidate_id and c_cid and c_cid == candidate_id)
        matches_sha = bool(cand_sha_l and c_sha and (c_sha == cand_sha_l or c_sha.startswith(cand_sha_l) or cand_sha_l.startswith(c_sha)))
        if matches_id or matches_sha:
            blocking.append(c)
    return blocking


async def evaluate_recovery_candidate(
    db: AsyncSession,
    *,
    investigation: Investigation,
    source_repo_slug: str,
    current_commit: str,
    candidate_commit: dict[str, Any],
    before_results: dict[str, dict[str, Any]],
    control: RunControl,
    evidence_mgr: EvidenceManager,
    regression_specs: list[ProbeSpec],
    repro_probe_ids: list[str],
    version_path: str = "/version",
    has_unresolved_conflicts: bool = False,
    evidence_integrity_ok: bool = True,
    min_independent_checks: int = 1,
) -> RecoveryCandidate:
    """Evaluate a single ancestor commit in an isolated workspace & fresh Docker sandbox."""
    git = GitService(control=control)
    sandbox = await asyncio.to_thread(SandboxManager, control, investigation.id)
    cand_sha = candidate_commit["commit_sha"]
    ws_name = f"{investigation.id[:8]}-cand-{cand_sha[:8]}"
    workspace_path: Path | None = None

    cand = RecoveryCandidate(
        investigation_id=investigation.id,
        current_commit_sha=current_commit,
        candidate_commit_sha=cand_sha,
        candidate_short_sha=cand_sha[:10],
        candidate_tag=", ".join(candidate_commit.get("tags", [])) or None,
        candidate_message=candidate_commit.get("message", ""),
        status=RecoveryStatus.VERIFYING,
    )
    db.add(cand)
    await db.flush()

    try:
        clone = await asyncio.to_thread(git.create_workspace_copy, source_repo_slug, ws_name, cand_sha)
        workspace_path = Path(clone["repo_path"])
        diff_text = await asyncio.to_thread(git.get_diff, workspace_path, cand_sha, current_commit)
        cand.diff_summary = diff_text

        after_results, health_ok, cand_version, _cid = await _run_specs_in_container(
            sandbox, workspace_path, "candidate", control, regression_specs, version_path=version_path
        )

        for pid, res in after_results.items():
            db.add(TestResult(
                investigation_id=investigation.id,
                candidate_id=cand.id,
                phase="candidate_verification",
                probe_id=pid,
                name=res["name"],
                status=res["status"],
                outcome=res.get("outcome"),
                commit_sha=cand_sha,
                http_method=res["method"],
                endpoint=res["endpoint"],
                http_status=res.get("http_status"),
                request_payload=res.get("request_payload"),
                expected_summary=res.get("expected_summary", ""),
                actual_summary=res.get("actual_summary", ""),
                response_body=res.get("response_body"),
                assertion_details=res.get("assertion_details", []),
                duration_ms=res.get("duration_ms", 0.0),
                evidence_id=res.get("evidence_id"),
            ))

        matrix, new_regressions = build_comparison_matrix(before_results, after_results, regression_specs)
        repro_ids = repro_probe_ids or [s.probe_id for s in regression_specs if s.role == "reproduction"]
        repro_fixed = bool(repro_ids) and all(
            after_results.get(pid, {}).get("outcome") == ProbeOutcome.PASS.value for pid in repro_ids
        )
        reg_passed = sum(1 for r in after_results.values() if r.get("outcome") == ProbeOutcome.PASS.value)
        reg_total = len(regression_specs)
        reg_failed = reg_total - reg_passed
        missing_count = sum(1 for m in matrix if m["outcome"] == "MISSING")

        digest = compute_candidate_digest(investigation.id, cand_sha, matrix)

        cand.repro_fixed = repro_fixed
        cand.health_ok = health_ok
        cand.regression_passed = reg_passed
        cand.regression_failed = reg_failed
        cand.regression_total = reg_total
        cand.new_regressions = new_regressions
        cand.comparison_matrix = matrix
        cand.evidence_digest = digest
        cand.verified_at = datetime.now(timezone.utc)
        if not cand.candidate_tag and cand_version:
            cand.candidate_tag = f"v{cand_version}"

        # Phase 6D: Explicit independent regression coverage check
        indep_passed, missing_coverage = compute_regression_coverage(
            regression_specs, repro_probe_ids, after_results, min_independent_checks=min_independent_checks
        )
        cand.independent_regression_count = indep_passed
        cand.missing_coverage = missing_coverage

        # Deterministic safety gate — ALL conditions mandatory
        reasons: list[str] = []
        if not health_ok:
            reasons.append("candidate failed health check")
        if not repro_ids:
            reasons.append("no reproduction probes configured")
        elif not repro_fixed:
            reasons.append("original incident still reproduced on candidate")
        if missing_count > 0:
            reasons.append(f"{missing_count} mandatory check(s) missing or skipped")
        if new_regressions:
            reasons.append(
                f"{len(new_regressions)} new regression(s): " + ", ".join(r["probe_id"] for r in new_regressions)
            )
        elif reg_failed > 0:
            reasons.append(f"{reg_failed} mandatory check(s) failed")
        if not evidence_integrity_ok:
            reasons.append("evidence integrity verification failed")
        if has_unresolved_conflicts:
            reasons.append("unresolved material evidence conflicts remain")

        # Distinguish genuine regression failure vs insufficient coverage!
        if reasons:
            cand.eligible_for_approval = False
            cand.status = RecoveryStatus.ROLLBACK_BLOCKED
            cand.block_reason = "; ".join(reasons + missing_coverage)
            cand.verification_summary = (
                f"ROLLBACK BLOCKED for candidate {cand_sha[:10]} (v{cand_version or '?'}): {cand.block_reason}."
            )
        elif missing_coverage:
            cand.eligible_for_approval = False
            cand.status = RecoveryStatus.INSUFFICIENT_REGRESSION_COVERAGE
            cand.block_reason = "; ".join(missing_coverage)
            cand.verification_summary = (
                f"INSUFFICIENT REGRESSION COVERAGE for candidate {cand_sha[:10]} (v{cand_version or '?'}): "
                f"health OK and original incident fixed ({reg_passed}/{reg_total}), but {cand.block_reason}"
            )
        else:
            cand.status = RecoveryStatus.AWAITING_APPROVAL
            cand.eligible_for_approval = True
            cand.verification_summary = (
                f"Candidate {cand_sha[:10]} (v{cand_version or '?'}) passed health check, "
                f"fixed all reproduction probes, passed {indep_passed} independent regression check(s) "
                f"({reg_passed}/{reg_total} total)."
            )

        if reasons:
            for rc in detect_recovery_conflicts(
                repro_fixed=repro_fixed,
                new_regressions=new_regressions,
                candidate_commit=cand_sha,
                candidate_id=cand.id,
            ):
                db.add(Conflict(
                    investigation_id=investigation.id,
                    conflict_type=rc.conflict_type,
                    title=rc.title,
                    description=rc.description,
                    evidence_refs=rc.evidence_refs,
                    impact=rc.impact,
                    resolution_status=rc.resolution_status,
                    final_decision=rc.final_decision,
                    scope=rc.scope,
                    candidate_id=rc.candidate_id,
                    candidate_commit_sha=rc.candidate_commit_sha,
                    # Unresolved/escalated conflicts MUST NOT carry a resolved_at timestamp!
                    resolved_at=datetime.now(timezone.utc) if rc.resolution_status == "RESOLVED" else None,
                ))
                investigation.conflict_count = (investigation.conflict_count or 0) + 1
                if rc.resolution_status != "RESOLVED":
                    investigation.unresolved_conflicts = (investigation.unresolved_conflicts or 0) + 1

        await evidence_mgr.store_json(
            investigation.id,
            "recovery",
            "candidate_matrix",
            f"Candidate verification matrix ({cand_sha[:10]})",
            "rollback_engine",
            f"candidate_{cand_sha[:8]}_matrix.json",
            {
                "candidate_commit": cand_sha,
                "candidate_version": cand_version,
                "current_commit": current_commit,
                "repro_fixed": repro_fixed,
                "health_ok": health_ok,
                "regression_passed": reg_passed,
                "regression_failed": reg_failed,
                "regression_total": reg_total,
                "eligible_for_approval": cand.eligible_for_approval,
                "independent_regression_count": indep_passed,
                "missing_coverage": missing_coverage,
                "block_reason": cand.block_reason,
                "evidence_digest": digest,
                "canonical_suite_digest": compute_canonical_suite_digest(regression_specs),
                "matrix": matrix,
            },
        )
        await db.flush()
        return cand
    finally:
        await asyncio.to_thread(sandbox.cleanup)
        if workspace_path:
            try:
                await asyncio.to_thread(git.cleanup_workspace, workspace_path)
            except Exception:
                pass


async def evaluate_multiple_candidates(
    db: AsyncSession,
    *,
    investigation: Investigation,
    source_repo_slug: str,
    current_commit: str,
    ancestor_commits: list[dict[str, Any]],
    before_results: dict[str, dict[str, Any]],
    control: RunControl,
    evidence_mgr: EvidenceManager,
    regression_specs: list[ProbeSpec],
    repro_probe_ids: list[str],
    version_path: str = "/version",
    max_candidates: int = 5,
    has_unresolved_conflicts: bool = False,
    evidence_integrity_ok: bool = True,
    min_independent_checks: int = 1,
) -> tuple[list[RecoveryCandidate], RecoveryCandidate | None]:
    """Evaluate up to `max_candidates` (capped at 5) ancestor commits and select nearest safe one."""
    limit = max(1, min(5, int(max_candidates or 5)))
    evaluated: list[RecoveryCandidate] = []
    nearest_safe: RecoveryCandidate | None = None

    for commit in ancestor_commits[:limit]:
        control.check()
        cand = await evaluate_recovery_candidate(
            db,
            investigation=investigation,
            source_repo_slug=source_repo_slug,
            current_commit=current_commit,
            candidate_commit=commit,
            before_results=before_results,
            control=control,
            evidence_mgr=evidence_mgr,
            regression_specs=regression_specs,
            repro_probe_ids=repro_probe_ids,
            version_path=version_path,
            has_unresolved_conflicts=has_unresolved_conflicts,
            evidence_integrity_ok=evidence_integrity_ok,
            min_independent_checks=min_independent_checks,
        )
        evaluated.append(cand)
        if cand.eligible_for_approval and nearest_safe is None:
            nearest_safe = cand
            # Stop once the nearest verified safe ancestor is found
            break

    if nearest_safe is not None:
        investigation.recovery_status = RecoveryStatus.AWAITING_APPROVAL
    elif evaluated and all(c.status == RecoveryStatus.INSUFFICIENT_REGRESSION_COVERAGE for c in evaluated):
        investigation.recovery_status = RecoveryStatus.INSUFFICIENT_REGRESSION_COVERAGE
    elif evaluated and any(c.status == RecoveryStatus.INSUFFICIENT_REGRESSION_COVERAGE for c in evaluated):
        investigation.recovery_status = RecoveryStatus.INSUFFICIENT_REGRESSION_COVERAGE
    elif evaluated:
        investigation.recovery_status = RecoveryStatus.ROLLBACK_BLOCKED

    await db.flush()
    return evaluated, nearest_safe


async def record_approval_decision(
    db: AsyncSession,
    *,
    investigation: Investigation,
    candidate: RecoveryCandidate,
    decision: str,
    approver_name: str,
    comment: str | None = None,
) -> RecoveryApproval:
    decision_up = decision.upper()
    if decision_up not in ("APPROVED", "REJECTED"):
        raise ValueError("Decision must be APPROVED or REJECTED")
    if decision_up == "APPROVED":
        if candidate.status == RecoveryStatus.INSUFFICIENT_REGRESSION_COVERAGE:
            raise ValueError(
                "Cannot approve candidate with INSUFFICIENT_REGRESSION_COVERAGE. "
                "Add independent regression checks covering unaffected behavior and re-run."
            )
        if not candidate.eligible_for_approval or candidate.status not in (
            RecoveryStatus.AWAITING_APPROVAL,
            RecoveryStatus.VERIFIED,
        ):
            raise ValueError(f"Cannot approve blocked or ineligible candidate (status={candidate.status}).")
        audit = investigation.verification_audit or {}
        if audit.get("blocks_recovery_approval"):
            raise ValueError(
                "Cannot approve recovery while verification audit flags unresolved material conflicts, "
                "inconsistent probe results, or tampered evidence."
            )
        blocking_conflicts = await find_blocking_conflicts_for_candidate(
            db,
            investigation_id=investigation.id,
            candidate_id=candidate.id,
            candidate_commit_sha=candidate.candidate_commit_sha,
        )
        if blocking_conflicts:
            raise ValueError(
                f"Cannot approve candidate {candidate.candidate_short_sha}: "
                f"{len(blocking_conflicts)} unresolved blocking conflict(s) apply "
                f"({', '.join(c.conflict_type for c in blocking_conflicts)})."
            )
    if not candidate.evidence_digest:
        raise ValueError("Candidate lacks verified evidence digest.")

    prior = (
        await db.execute(
            select(RecoveryApproval).where(
                RecoveryApproval.candidate_id == candidate.id,
                RecoveryApproval.is_valid.is_(True),
            )
        )
    ).scalars().all()
    for p in prior:
        p.is_valid = False
        p.invalidated_reason = "Superseded by newer approval decision"

    approval = RecoveryApproval(
        investigation_id=investigation.id,
        candidate_id=candidate.id,
        bound_commit_sha=candidate.candidate_commit_sha,
        bound_current_commit_sha=candidate.current_commit_sha,
        bound_evidence_digest=candidate.evidence_digest,
        decision=decision_up,
        approver_name=approver_name or "human-operator",
        comment=comment,
        is_valid=True,
    )
    db.add(approval)

    now = datetime.now(timezone.utc)
    if investigation.approval_wait_started_at and investigation.approval_wait_duration_ms is None:
        wst = investigation.approval_wait_started_at
        if wst.tzinfo is None:
            wst = wst.replace(tzinfo=timezone.utc)
        investigation.approval_wait_duration_ms = round(max(0.0, (now - wst).total_seconds() * 1000.0), 1)

    if decision_up == "APPROVED":
        candidate.status = RecoveryStatus.APPROVED
        investigation.recovery_status = RecoveryStatus.APPROVED
    else:
        candidate.status = RecoveryStatus.REJECTED
        investigation.recovery_status = RecoveryStatus.REJECTED
        investigation.status = InvestigationStatus.HUMAN_INTERVENTION_REQUIRED
        investigation.finished_at = now

    db.add(AuditEvent(
        investigation_id=investigation.id,
        source="human_approval",
        level="INFO" if decision_up == "APPROVED" else "WARN",
        event_type="approval_decision",
        message=f"Operator '{approver_name}' {decision_up} candidate {candidate.candidate_short_sha}",
        details={"bound_commit": candidate.candidate_commit_sha, "bound_digest": candidate.evidence_digest, "comment": comment},
    ))
    await db.flush()
    return approval


async def execute_verified_rollback(
    db: AsyncSession,
    *,
    investigation: Investigation,
    candidate: RecoveryCandidate,
    regression_specs: list[ProbeSpec] | None = None,
    repro_probe_ids: list[str] | None = None,
) -> RecoveryResult:
    """Apply approved rollback strictly to managed_deploy/<slug> and re-verify in Docker.

    Phase 9.1 hardened pre-execution revalidation (ALL checks happen BEFORE any Git change):
    1. Reject duplicate recovery execution on an already-recovered candidate.
    2. Validate explicit valid human approval exists.
    3. Recompute verification digest from persisted comparison_matrix and verify exact match
       against BOTH approval.bound_evidence_digest AND candidate.evidence_digest.
    4. Verify EVERY persisted Evidence file on disk matches its recorded SHA-256 checksum.
    5. Recheck unresolved material conflicts & verification audit blocks.
    6. Reconstruct exact probe suite WITHOUT silently ignoring invalid custom specs.
    7. Confirm reconstructed suite matches approved comparison_matrix probe IDs and
       still satisfies independent regression coverage.
    8. Confirm approved commit SHA still exists in the source Git repository.
    """
    from app.models.investigation import Evidence as EvidenceModel

    # 1. Duplicate recovery execution guard
    prior_success = (
        await db.execute(
            select(RecoveryResult).where(
                RecoveryResult.candidate_id == candidate.id,
                RecoveryResult.status == RecoveryStatus.ROLLBACK_SUCCESSFUL,
            )
        )
    ).scalars().first()
    if prior_success is not None or candidate.status == RecoveryStatus.ROLLBACK_SUCCESSFUL:
        raise ValueError("Duplicate recovery execution blocked: this candidate has already been successfully rolled back.")

    # 2. Explicit valid human approval
    approval = (
        await db.execute(
            select(RecoveryApproval)
            .where(
                RecoveryApproval.candidate_id == candidate.id,
                RecoveryApproval.is_valid.is_(True),
                RecoveryApproval.decision == "APPROVED",
            )
            .order_by(RecoveryApproval.decided_at.desc())
        )
    ).scalars().first()

    if not approval:
        raise PermissionError("Explicit valid human approval is required before rollback execution.")

    async def _invalidate(reason: str) -> None:
        approval.is_valid = False
        approval.invalidated_reason = reason
        db.add(AuditEvent(
            investigation_id=investigation.id,
            source="rollback_engine",
            level="ERROR",
            event_type="approval_invalidated",
            message=f"Approval invalidated before rollback: {reason}",
            details={"approval_id": approval.id, "candidate_commit": candidate.candidate_commit_sha},
        ))
        await db.commit()

    if approval.bound_commit_sha != candidate.candidate_commit_sha:
        await _invalidate("Candidate commit SHA changed after approval")
        raise PermissionError("Approval invalidated: candidate commit SHA mismatch.")

    if approval.bound_current_commit_sha and approval.bound_current_commit_sha != candidate.current_commit_sha:
        await _invalidate("Expected source faulty commit changed after approval")
        raise PermissionError("Approval invalidated: expected current commit SHA mismatch.")

    if approval.bound_evidence_digest != candidate.evidence_digest:
        await _invalidate("Verification evidence digest mismatch")
        raise PermissionError("Approval invalidated: evidence digest mismatch.")

    if not candidate.eligible_for_approval:
        await _invalidate("Candidate is no longer eligible for approval")
        raise PermissionError("Rollback blocked: candidate failed mandatory verification gates.")

    # 3. Recompute candidate digest directly from persisted verification matrix
    persisted_matrix = list(candidate.comparison_matrix or [])
    if not persisted_matrix:
        await _invalidate("Candidate verification matrix is missing")
        raise PermissionError("Approval invalidated: candidate verification matrix is missing.")
    recomputed_digest = compute_candidate_digest(investigation.id, candidate.candidate_commit_sha, persisted_matrix)
    if recomputed_digest != approval.bound_evidence_digest or recomputed_digest != candidate.evidence_digest:
        await _invalidate("Persisted verification matrix was modified after approval")
        raise PermissionError("Approval invalidated: recomputed verification matrix digest does not match approved digest.")

    # 4. Recheck candidate-scoped & investigation-wide unresolved material conflicts (fail-closed!)
    blocking_conflicts = await find_blocking_conflicts_for_candidate(
        db,
        investigation_id=investigation.id,
        candidate_id=candidate.id,
        candidate_commit_sha=candidate.candidate_commit_sha,
    )
    if blocking_conflicts:
        summary_c = ", ".join(f"{c.conflict_type}[scope={getattr(c, 'scope', 'INVESTIGATION')}]" for c in blocking_conflicts[:3])
        await _invalidate(f"Unresolved blocking conflict(s) remain: {summary_c}")
        raise PermissionError(f"Rollback blocked: unresolved blocking conflict(s) remain ({summary_c}).")
    if (investigation.verification_audit or {}).get("blocks_recovery_approval"):
        await _invalidate("Verification audit blocks recovery approval")
        raise PermissionError("Rollback blocked: independent verification audit flags integrity or consistency issues.")

    # 5. Re-verify persisted evidence files on disk against SHA-256 values
    evidence_mgr = EvidenceManager(db)
    ev_rows = (
        await db.execute(select(EvidenceModel).where(EvidenceModel.investigation_id == investigation.id))
    ).scalars().all()
    bad_evidence: list[str] = []
    for er in ev_rows:
        chk = evidence_mgr.verify_row(er)
        if not chk.get("valid"):
            bad_evidence.append(f"{er.title or er.rel_path}: {chk.get('reason', 'integrity mismatch')}")
    if bad_evidence:
        await _invalidate("Evidence integrity check failed: " + "; ".join(bad_evidence[:3]))
        raise PermissionError("Rollback blocked: evidence file(s) missing, modified, or unreadable (" + "; ".join(bad_evidence[:3]) + ").")

    # 6. Resolve exact active probe suite (HTTP probes OR frozen Mode A browser_tests!)
    is_browser_suite = (
        regression_specs is None
        and isinstance(investigation.custom_probe_spec, dict)
        and isinstance(investigation.custom_probe_spec.get("browser_tests"), list)
    )
    browser_tests: list[dict[str, Any]] = []
    if is_browser_suite:
        from app.services.browser_recovery import (
            compute_browser_regression_coverage,
            compute_browser_suite_digest,
            run_browser_suite_in_sandbox,
        )
        browser_tests = list(investigation.custom_probe_spec["browser_tests"])
        repro_probe_ids = list(investigation.custom_probe_spec.get("repro_test_ids") or [])
        approved_probe_ids = {m.get("probe_id") for m in persisted_matrix if isinstance(m, dict) and m.get("probe_id")}
        current_probe_ids = {str(t.get("test_id")) for t in browser_tests if t.get("test_id")}
        if current_probe_ids != approved_probe_ids:
            await _invalidate("Frozen browser verification suite changed after approval")
            raise PermissionError("Approval invalidated: frozen browser test suite no longer matches approved matrix.")
        cand_ev = next(
            (er for er in ev_rows if er.kind == "candidate_matrix" and (candidate.candidate_commit_sha[:8] in (er.rel_path or ""))),
            None,
        )
        if cand_ev is not None:
            cand_ev_data = json.loads(evidence_mgr.read_verified_bytes(cand_ev).decode("utf-8"))
            rec_dig = cand_ev_data.get("canonical_suite_digest")
            if rec_dig and compute_browser_suite_digest(browser_tests) != rec_dig:
                await _invalidate("Frozen browser test definitions modified after approval")
                raise PermissionError("Approval invalidated: browser test definitions changed after approval.")
        matrix_after_map = {
            m["probe_id"]: {"status": m.get("after_status", "FAIL")}
            for m in persisted_matrix if isinstance(m, dict) and m.get("probe_id")
        }
        _, missing_cov = compute_browser_regression_coverage(
            browser_tests, repro_probe_ids, matrix_after_map, min_independent_checks=1
        )
        if missing_cov:
            await _invalidate("Insufficient independent browser regression coverage: " + "; ".join(missing_cov))
            raise PermissionError("Rollback blocked: " + "; ".join(missing_cov))
        total_suite_len = len(browser_tests)
    else:
        if regression_specs is None:
            from app.services.probe_engine import generic_health_probe, select_profile
            prof = select_profile(profile_id=investigation.profile_id, repo_slug=investigation.repo_slug)
            specs: list[ProbeSpec] = list(prof.probes) if prof else [generic_health_probe()]
            if investigation.custom_probe_spec:
                try:
                    raw_spec = investigation.custom_probe_spec
                    if isinstance(raw_spec, dict) and "probes" in raw_spec and isinstance(raw_spec["probes"], list):
                        for sp in raw_spec["probes"]:
                            specs.append(ProbeSpec.model_validate(sp))
                    else:
                        specs.append(ProbeSpec.model_validate(raw_spec))
                except Exception as exc:
                    await _invalidate(f"Custom verification probe reconstruction failed: {exc}")
                    raise PermissionError(f"Rollback blocked: invalid custom verification probe could not be reconstructed ({exc}).")
            regression_specs = [s for s in specs if s.role in ("health", "reproduction", "regression")]
            repro_probe_ids = [s.probe_id for s in regression_specs if s.role == "reproduction"]

        # 7. Confirm exact approved verification suite matches persisted comparison_matrix, canonical spec digest & coverage
        approved_probe_ids = {m.get("probe_id") for m in persisted_matrix if isinstance(m, dict) and m.get("probe_id")}
        current_probe_ids = {s.probe_id for s in regression_specs}
        if current_probe_ids != approved_probe_ids:
            await _invalidate(f"Mandatory regression suite changed (approved={sorted(approved_probe_ids)}, current={sorted(current_probe_ids)})")
            raise PermissionError("Approval invalidated: mandatory verification suite no longer matches the approved matrix.")

        # Verify full canonical probe spec digest (method, path, query, payload, expected_status, assertions, role)
        cand_ev = next(
            (er for er in ev_rows if er.kind == "candidate_matrix" and (candidate.candidate_commit_sha[:8] in (er.rel_path or ""))),
            None,
        )
        if cand_ev is not None:
            try:
                cand_ev_data = json.loads(evidence_mgr.read_verified_bytes(cand_ev).decode("utf-8"))
                recorded_suite_digest = cand_ev_data.get("canonical_suite_digest")
                if recorded_suite_digest:
                    current_suite_digest = compute_canonical_suite_digest(regression_specs)
                    if current_suite_digest != recorded_suite_digest:
                        await _invalidate("Canonical probe specification digest mismatch (parameters/assertions/role modified)")
                        raise PermissionError("Approval invalidated: verification probe specifications changed after approval.")
            except PermissionError:
                raise
            except Exception as exc:
                await _invalidate(f"Could not verify canonical probe specification digest: {exc}")
                raise PermissionError("Approval invalidated: canonical suite digest unreadable.")

        r_ids_check = repro_probe_ids or [s.probe_id for s in regression_specs if s.role == "reproduction"]
        matrix_after_map = {
            m["probe_id"]: {"outcome": m.get("after_outcome") or ("PASS" if m.get("after_status") == "PASS" else "ASSERTION_FAILED")}
            for m in persisted_matrix if isinstance(m, dict) and m.get("probe_id")
        }
        indep_count, missing_cov = compute_regression_coverage(
            regression_specs, r_ids_check, matrix_after_map, min_independent_checks=1
        )
        if missing_cov:
            await _invalidate("Insufficient independent regression coverage: " + "; ".join(missing_cov))
            raise PermissionError("Rollback blocked: " + "; ".join(missing_cov))
        total_suite_len = len(regression_specs)

    # 8. Confirm approved commit still exists in source Git repository BEFORE mutating anything
    control = RunControl(settings.docker_timeout)
    git = GitService(control=control)
    _, source_path = git.resolve_source_path(investigation.repo_slug)
    if source_path is None:
        raise ValueError("Managed rollback is restricted to controlled/registered local repositories.")
    if (source_path / ".git").exists():
        known_shas = {c["commit_sha"] for c in git.list_commits(source_path, max_count=50)}
        if candidate.candidate_commit_sha not in known_shas:
            await _invalidate("Approved commit SHA is no longer present in repository history")
            raise PermissionError(f"Approval invalidated: commit {candidate.candidate_short_sha} is not available in source repository.")

    investigation.status = InvestigationStatus.ROLLBACK_IN_PROGRESS
    await db.commit()
    rec_t0 = datetime.now(timezone.utc)

    expected_curr = approval.bound_current_commit_sha or candidate.current_commit_sha
    applied = await asyncio.to_thread(
        git.apply_managed_rollback,
        investigation.repo_slug,
        source_path,
        candidate.candidate_commit_sha,
        investigation_id=investigation.id,
        expected_current_commit=expected_curr,
    )
    deploy_path = Path(applied["deploy_path"])

    # Guard 1: Deployment HEAD drift detected — fail closed without changing HEAD!
    if applied.get("drift_detected"):
        reason = (
            f"Deployment HEAD drift detected: expected {expected_curr[:10]}, "
            f"found {applied['previous_commit'][:10]} in isolated managed deployment."
        )
        await _invalidate(reason)
        investigation.status = InvestigationStatus.HUMAN_INTERVENTION_REQUIRED
        investigation.recovery_status = RecoveryStatus.ROLLBACK_BLOCKED
        await db.commit()
        raise PermissionError(reason)

    # Guard 2: Managed deployment already contains target commit — NEVER report a no-op as ROLLBACK_SUCCESSFUL!
    if applied.get("already_at_target"):
        msg = (
            f"ALREADY_AT_TARGET: Managed deployment is already at commit {applied['restored_commit'][:10]}; "
            "no rollback transition occurred."
        )
        rec_result = RecoveryResult(
            investigation_id=investigation.id,
            candidate_id=candidate.id,
            approval_id=approval.id,
            status=RecoveryStatus.ALREADY_AT_TARGET,
            previous_commit_sha=applied["previous_commit"],
            restored_commit_sha=applied["restored_commit"],
            deployment_before_sha=applied["previous_commit"],
            deployment_after_sha=applied["restored_commit"],
            deploy_path=str(deploy_path),
            post_health_ok=False,
            post_repro_fixed=False,
            post_regression_passed=0,
            post_regression_total=total_suite_len,
            summary=msg,
            verification_details={"already_at_target": True, "head_changed": False, "verified_commit_match": True},
        )
        db.add(rec_result)
        candidate.status = RecoveryStatus.ALREADY_AT_TARGET
        investigation.recovery_status = RecoveryStatus.ALREADY_AT_TARGET
        investigation.status = InvestigationStatus.HUMAN_INTERVENTION_REQUIRED
        investigation.finished_at = datetime.now(timezone.utc)
        db.add(AuditEvent(
            investigation_id=investigation.id,
            source="rollback_engine",
            level="WARN",
            event_type="rollback_already_at_target",
            message=msg,
            details={"deploy_head": applied["previous_commit"], "target_commit": candidate.candidate_commit_sha},
        ))
        await db.commit()
        return rec_result

    sandbox = await asyncio.to_thread(SandboxManager, control, f"{investigation.id}-post")
    try:
        if is_browser_suite:
            post_results, post_health_ok, post_version = await run_browser_suite_in_sandbox(
                deploy_path,
                browser_tests,
                investigation_id=f"{investigation.id}-post",
                evidence_investigation_id=investigation.id,
                control=control,
                evidence_mgr=evidence_mgr,
                role="post-recovery",
                phase="post_recovery",
                commit_sha=applied["restored_commit"],
                candidate_id=candidate.id,
                screenshot_type="post_recovery_verification",
            )
            r_ids = list(repro_probe_ids or [])
            post_total = len(browser_tests)
        else:
            post_results, post_health_ok, post_version, _cid = await _run_specs_in_container(
                sandbox, deploy_path, "post-recovery", control, regression_specs
            )
            r_ids = repro_probe_ids or [s.probe_id for s in regression_specs if s.role == "reproduction"]
            post_total = len(regression_specs)

        for pid, res in post_results.items():
            db.add(TestResult(
                investigation_id=investigation.id,
                candidate_id=candidate.id,
                phase="post_recovery",
                probe_id=pid,
                name=res["name"],
                status=res["status"],
                outcome=res.get("outcome"),
                commit_sha=applied["restored_commit"],
                http_method=res["method"],
                endpoint=res["endpoint"],
                http_status=res.get("http_status"),
                request_payload=res.get("request_payload"),
                expected_summary=res.get("expected_summary", ""),
                actual_summary=res.get("actual_summary", ""),
                response_body=res.get("response_body"),
                assertion_details=res.get("assertion_details", []),
                duration_ms=res.get("duration_ms", 0.0),
                evidence_id=res.get("evidence_id"),
            ))

        post_repro_fixed = bool(r_ids) and all(
            post_results.get(pid, {}).get("outcome") == ProbeOutcome.PASS.value for pid in r_ids
        )
        post_passed = sum(1 for r in post_results.values() if r.get("outcome") == ProbeOutcome.PASS.value)
        success = (
            bool(applied["verified_match"])
            and bool(applied.get("head_changed"))
            and post_health_ok
            and post_repro_fixed
            and post_passed == post_total
        )

        restored_on_failure = False
        final_deploy_head = applied["restored_commit"]
        if not success and applied.get("head_changed") and applied.get("previous_commit"):
            try:
                final_deploy_head = await asyncio.to_thread(git.checkout_commit, deploy_path, applied["previous_commit"])
                restored_on_failure = final_deploy_head.startswith(applied["previous_commit"][:10])
            except Exception:
                restored_on_failure = False

        final_status = RecoveryStatus.ROLLBACK_SUCCESSFUL if success else RecoveryStatus.POST_RECOVERY_FAILED
        summary = (
            f"Rollback {applied['previous_commit'][:10]} -> {applied['restored_commit'][:10]} (v{post_version or '?'}) "
            f"succeeded in isolated managed deploy. Post-recovery verification passed {post_passed}/{post_total} checks with health OK."
            if success
            else (
                f"Post-recovery verification FAILED on {applied['restored_commit'][:10]} ({post_passed}/{post_total} passed). "
                + (
                    f"Managed deployment safely restored to {final_deploy_head[:10]}."
                    if restored_on_failure
                    else "Manual inspection of managed deployment required."
                )
            )
        )

        rec_result = RecoveryResult(
            investigation_id=investigation.id,
            candidate_id=candidate.id,
            approval_id=approval.id,
            status=final_status,
            previous_commit_sha=applied["previous_commit"],
            restored_commit_sha=applied["restored_commit"],
            deployment_before_sha=applied["previous_commit"],
            deployment_after_sha=final_deploy_head,
            restored_on_failure=restored_on_failure,
            deploy_path=str(deploy_path),
            post_health_ok=post_health_ok,
            post_repro_fixed=post_repro_fixed,
            post_regression_passed=post_passed,
            post_regression_total=post_total,
            summary=summary,
            verification_details={
                "post_version": post_version,
                "verified_commit_match": applied["verified_match"],
                "head_changed": applied.get("head_changed", False),
                "restored_on_failure": restored_on_failure,
            },
        )
        db.add(rec_result)
        candidate.status = final_status
        investigation.recovery_status = final_status
        investigation.status = InvestigationStatus.COMPLETED if success else InvestigationStatus.HUMAN_INTERVENTION_REQUIRED
        rec_elapsed = round(max(0.0, (datetime.now(timezone.utc) - rec_t0).total_seconds() * 1000.0), 1)
        investigation.recovery_verify_duration_ms = round((investigation.recovery_verify_duration_ms or 0.0) + rec_elapsed, 1)
        investigation.finished_at = datetime.now(timezone.utc)

        await evidence_mgr.store_json(
            investigation.id,
            "post_recovery",
            "post_recovery_verification",
            f"Post-recovery verification ({applied['restored_commit'][:10]})",
            "rollback_engine",
            "post_recovery_results.json",
            {
                "status": final_status,
                "previous_commit": applied["previous_commit"],
                "restored_commit": applied["restored_commit"],
                "post_version": post_version,
                "post_health_ok": post_health_ok,
                "post_repro_fixed": post_repro_fixed,
                "post_regression_passed": post_passed,
                "post_regression_total": post_total,
                "results": post_results,
            },
        )
        db.add(AuditEvent(
            investigation_id=investigation.id,
            source="rollback_engine",
            level="INFO" if success else "ERROR",
            event_type="rollback_complete",
            message=summary,
            details={"restored_commit": applied["restored_commit"], "post_passed": post_passed, "post_total": post_total},
        ))
        await db.commit()
        return rec_result
    finally:
        await asyncio.to_thread(sandbox.cleanup)
