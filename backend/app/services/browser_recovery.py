"""Unified Browser-Based Recovery Verification for Mode A & GitHub Snapshots.

Reuses ResolveQ's exact existing infrastructure:
- Immutable local Git snapshots / source repos (never touches remote GitHub)
- Hardened isolated browser Docker sandboxes (non-root, cap_drop=ALL, loopback-only)
- Candidate-scoped FIX_VS_REGRESSION_CONFLICT records (resolved_at=None when unresolved)
- SHA-256 EvidenceManager & canonical frozen browser-test suite digest binding
- Investigation-specific isolated managed deployments
- Independent non-homepage regression coverage gate (a page load alone NEVER qualifies)
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.config import APP_ROOT, settings
from app.models.investigation import (
    Conflict,
    Investigation,
    RecoveryCandidate,
    RecoveryStatus,
    TestResult,
)
from app.schemas.common import SandboxConfig
from app.services.browser_service import run_sandbox_functional_tests
from app.services.build_manager import BuildManager
from app.services.conflict_engine import detect_recovery_conflicts
from app.services.evidence_manager import EvidenceManager
from app.services.git_service import GitService
from app.services.health_checker import HealthChecker
from app.services.project_detector import detect_project
from app.services.sandbox_manager import SandboxError, SandboxManager
from app.worker.control import RunControl


def compute_browser_suite_digest(browser_tests: list[dict[str, Any]]) -> str:
    """Bind approval strictly to frozen browser test definitions."""
    canonical = sorted(
        [
            {
                "test_id": t.get("test_id"),
                "type": t.get("type"),
                "definition": t.get("definition"),
            }
            for t in browser_tests
        ],
        key=lambda x: str(x.get("test_id") or ""),
    )
    return hashlib.sha256(json.dumps(canonical, sort_keys=True).encode("utf-8")).hexdigest()


def compute_browser_regression_coverage(
    browser_tests: list[dict[str, Any]],
    repro_test_ids: list[str],
    after_results: dict[str, dict[str, Any]],
    *,
    min_independent_checks: int = 1,
) -> tuple[int, list[str]]:
    """Require at least 1 independent non-homepage functional/navigation regression check beyond repro.

    A homepage load (HOME-001) alone NEVER qualifies as sufficient regression coverage.
    """
    repro_set = set(repro_test_ids)
    independent_defined = 0
    independent_passed = 0
    for t in browser_tests:
        tid = str(t.get("test_id") or "")
        if tid in repro_set or tid == "HOME-001":
            continue
        independent_defined += 1
        if (after_results.get(tid) or {}).get("status") == "PASS":
            independent_passed += 1

    missing: list[str] = []
    if independent_defined < min_independent_checks:
        missing.append(
            f"At least {min_independent_checks} independent non-homepage browser/API regression check(s) required "
            f"(page load HOME-001 alone is insufficient; found {independent_defined})."
        )
    elif independent_passed < min_independent_checks:
        missing.append(
            f"Only {independent_passed}/{independent_defined} independent browser/API regression check(s) passed "
            f"(minimum required: {min_independent_checks})."
        )
    return independent_passed, missing


def _select_browser_image(framework: str) -> str:
    if framework in ("nextjs", "vite-react", "express", "nodejs"):
        return settings.sandbox_node_image
    return settings.sandbox_python_browser_image


async def run_browser_suite_in_sandbox(
    workspace_path: Path,
    browser_tests: list[dict[str, Any]],
    *,
    investigation_id: str,
    control: RunControl,
    evidence_mgr: EvidenceManager,
    role: str = "browser-cand",
    evidence_investigation_id: str | None = None,
    phase: str = "candidate_verification",
    commit_sha: str | None = None,
    candidate_id: str | None = None,
    screenshot_type: str | None = None,
) -> tuple[dict[str, dict[str, Any]], bool, str]:
    """Launch an isolated hardened browser container and run the frozen browser test definitions."""
    def _blocking(fn, *args, **kwargs):
        return asyncio.to_thread(fn, *args, **kwargs)

    config = await _blocking(detect_project, workspace_path)
    image = _select_browser_image(config.framework)
    sandbox = await _blocking(SandboxManager, control, investigation_id)
    if not await _blocking(sandbox.image_exists, image):
        raise SandboxError(f"Hardened browser image '{image}' is not available locally.")

    seccomp_path = None
    sp = (APP_ROOT / "backend" / settings.seccomp_browser_path).resolve()
    if sp.is_file():
        seccomp_path = str(sp)

    info = await _blocking(
        sandbox.create,
        SandboxConfig(
            image=image,
            cpu_limit=settings.docker_cpu_limit,
            memory_limit="1536m",
            pids_limit=512,
            timeout=min(240.0, control.remaining),
            browser_enabled=True,
            seccomp_profile=seccomp_path,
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
            sandbox,
            container_id,
            config.expected_port,
            control,
            _blocking,
            exec_id=exec_id,
            fallback_paths=("/", "/openapi.json"),
        )
        results_by_id: dict[str, dict[str, Any]] = {}
        if health.is_healthy:
            base_url = f"http://127.0.0.1:{config.expected_port}"
            exec_out = await run_sandbox_functional_tests(
                sandbox=sandbox,
                container_id=container_id,
                base_url=base_url,
                investigation_id=evidence_investigation_id or investigation_id,
                session_id=uuid.uuid4().hex[:16],
                test_items=browser_tests,
                evidence_mgr=evidence_mgr,
                blocking=_blocking,
                phase=phase,
                execution_id=uuid.uuid4().hex[:8],
                commit_sha=commit_sha,
                candidate_id=candidate_id,
                screenshot_type=screenshot_type,
            )
            for item in exec_out:
                res = item["result"]
                passed = str(res.get("status", "")).upper() == "PASS"
                tid = str(item["test_id"])
                defn = item.get("definition") or {}
                endpoint = (
                    defn.get("request", {}).get("path")
                    or next((s.get("target") for s in defn.get("steps", []) if s.get("action") == "goto"), "/")
                )
                results_by_id[tid] = {
                    "probe_id": tid,
                    "name": item.get("title") or tid,
                    "method": defn.get("request", {}).get("method", "UI"),
                    "endpoint": endpoint,
                    "status": "PASS" if passed else "FAIL",
                    "outcome": "PASS" if passed else "ASSERTION_FAILED",
                    "http_status": res.get("http_status") if res.get("http_status") is not None else (200 if passed else None),
                    "expected_summary": f"provenance={item.get('expected_provenance', 'dom_observation')}",
                    "actual_summary": res.get("error") or f"status={res.get('status')}",
                    "assertion_details": res.get("assertions", []),
                    "duration_ms": float(res.get("duration_ms") or 0.0),
                    "evidence_id": item.get("screenshot_evidence_id"),
                }
        return results_by_id, health.is_healthy, config.framework
    finally:
        await _blocking(sandbox.destroy, container_id)


async def evaluate_browser_recovery_candidates(
    db: AsyncSession,
    *,
    investigation: Investigation,
    source_repo_slug: str,
    current_commit: str,
    ancestor_commits: list[dict[str, Any]],
    before_results: dict[str, dict[str, Any]],
    control: RunControl,
    evidence_mgr: EvidenceManager,
    browser_tests: list[dict[str, Any]],
    repro_test_ids: list[str],
    max_candidates: int = 5,
    min_independent_checks: int = 1,
) -> tuple[list[RecoveryCandidate], RecoveryCandidate | None]:
    """Evaluate ancestor commits using the exact frozen browser test suite."""
    from app.services.rollback_engine import build_comparison_matrix, compute_candidate_digest

    limit = max(1, min(5, int(max_candidates or 5)))
    evaluated: list[RecoveryCandidate] = []
    nearest_safe: RecoveryCandidate | None = None
    suite_digest = compute_browser_suite_digest(browser_tests)
    git = GitService(control=control)
    from app.services.failure_taxonomy import classify_browser_failure, is_shared_automation_failure
    revision_failure_cats: list[dict[str, Any]] = []

    for commit in ancestor_commits[:limit]:
        control.check()
        cand_sha = commit["commit_sha"]
        ws_name = f"{investigation.id[:8]}-bcand-{cand_sha[:8]}"
        workspace_path: Path | None = None

        cand = RecoveryCandidate(
            investigation_id=investigation.id,
            current_commit_sha=current_commit,
            candidate_commit_sha=cand_sha,
            candidate_short_sha=cand_sha[:10],
            candidate_tag=", ".join(commit.get("tags", [])) or None,
            candidate_message=commit.get("message", ""),
            status=RecoveryStatus.VERIFYING,
        )
        db.add(cand)
        await db.flush()

        try:
            clone = await asyncio.to_thread(git.create_workspace_copy, source_repo_slug, ws_name, cand_sha)
            workspace_path = Path(clone["repo_path"])
            cand.diff_summary = await asyncio.to_thread(git.get_diff, workspace_path, cand_sha, current_commit)

            after_results, health_ok, _fw = await run_browser_suite_in_sandbox(
                workspace_path,
                browser_tests,
                investigation_id=investigation.id,
                evidence_investigation_id=investigation.id,
                control=control,
                evidence_mgr=evidence_mgr,
                role="browser-cand",
                phase="candidate_verification",
                commit_sha=cand_sha,
                candidate_id=cand.id,
                screenshot_type="candidate_preview",
            )

            for tid, res in after_results.items():
                db.add(TestResult(
                    investigation_id=investigation.id,
                    candidate_id=cand.id,
                    phase="candidate_verification",
                    probe_id=tid,
                    name=res["name"],
                    status=res["status"],
                    outcome=res["outcome"],
                    commit_sha=cand_sha,
                    http_method=res["method"],
                    endpoint=res["endpoint"],
                    http_status=res.get("http_status"),
                    expected_summary=res["expected_summary"],
                    actual_summary=res["actual_summary"],
                    assertion_details=res.get("assertion_details", []),
                    duration_ms=res["duration_ms"],
                    evidence_id=res.get("evidence_id"),
                ))

            # Build comparison matrix aligned to browser_tests
            matrix: list[dict[str, Any]] = []
            new_regressions: list[dict[str, Any]] = []
            for t in browser_tests:
                tid = str(t["test_id"])
                b = before_results.get(tid)
                a = after_results.get(tid)
                bs = b["status"] if b else "N/A"
                ast_s = a["status"] if a else "MISSING"
                if bs == "FAIL" and ast_s == "PASS":
                    out = "FIXED"
                elif bs == "PASS" and ast_s != "PASS":
                    out = "REGRESSION"
                    new_regressions.append({
                        "probe_id": tid,
                        "name": (a or b or {}).get("name", tid),
                        "before_status": bs,
                        "after_status": ast_s,
                        "detail": (a or {}).get("actual_summary", "Missing result"),
                    })
                elif ast_s == "PASS":
                    out = "STABLE_PASS"
                elif ast_s == "MISSING":
                    out = "MISSING"
                else:
                    out = "STILL_FAILING"
                matrix.append({
                    "probe_id": tid,
                    "name": (a or b or {}).get("name", t.get("title", tid)),
                    "before_status": bs,
                    "after_status": ast_s,
                    "before_outcome": b.get("outcome") if b else None,
                    "after_outcome": a.get("outcome") if a else None,
                    "before_summary": b.get("actual_summary", "") if b else "",
                    "after_summary": a.get("actual_summary", "") if a else "",
                    "before_http": b.get("http_status") if b else None,
                    "after_http": a.get("http_status") if a else None,
                    "outcome": out,
                })

            repro_fixed = bool(repro_test_ids) and all(
                (after_results.get(tid) or {}).get("status") == "PASS" for tid in repro_test_ids
            )
            reg_passed = sum(1 for r in after_results.values() if r.get("status") == "PASS")
            reg_total = len(browser_tests)
            reg_failed = reg_total - reg_passed
            missing_cnt = sum(1 for m in matrix if m["outcome"] == "MISSING")
            indep_passed, missing_cov = compute_browser_regression_coverage(
                browser_tests, repro_test_ids, after_results, min_independent_checks=min_independent_checks
            )

            digest = compute_candidate_digest(investigation.id, cand_sha, matrix)
            cand.repro_fixed = repro_fixed
            cand.health_ok = health_ok
            cand.regression_passed = reg_passed
            cand.regression_failed = reg_failed
            cand.regression_total = reg_total
            cand.new_regressions = new_regressions
            cand.comparison_matrix = matrix
            cand.evidence_digest = digest
            cand.independent_regression_count = indep_passed
            cand.missing_coverage = missing_cov
            cand.verified_at = datetime.now(timezone.utc)

            reasons: list[str] = []
            if not health_ok:
                reasons.append("candidate failed health check")
            if not repro_fixed:
                reasons.append("original browser defect still reproduced on candidate")
            if missing_cnt > 0:
                reasons.append(f"{missing_cnt} mandatory browser check(s) missing")
            if new_regressions:
                reasons.append(
                    f"{len(new_regressions)} new regression(s): " + ", ".join(r["probe_id"] for r in new_regressions)
                )
            elif reg_failed > 0:
                reasons.append(f"{reg_failed} mandatory browser check(s) failed")

            if reasons:
                cand.eligible_for_approval = False
                cand.status = RecoveryStatus.ROLLBACK_BLOCKED
                cand.block_reason = "; ".join(reasons + missing_cov)
                cand.verification_summary = f"ROLLBACK BLOCKED for {cand_sha[:10]}: {cand.block_reason}."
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
                        resolved_at=None,
                    ))
                    investigation.conflict_count = (investigation.conflict_count or 0) + 1
                    investigation.unresolved_conflicts = (investigation.unresolved_conflicts or 0) + 1
            elif missing_cov:
                cand.eligible_for_approval = False
                cand.status = RecoveryStatus.INSUFFICIENT_REGRESSION_COVERAGE
                cand.block_reason = "; ".join(missing_cov)
                cand.verification_summary = (
                    f"INSUFFICIENT REGRESSION COVERAGE for {cand_sha[:10]}: defect fixed ({reg_passed}/{reg_total}), "
                    f"but {cand.block_reason}"
                )
            else:
                cand.eligible_for_approval = True
                cand.status = RecoveryStatus.AWAITING_APPROVAL
                cand.verification_summary = (
                    f"Candidate {cand_sha[:10]} passed health check, fixed all reproducible browser defects, "
                    f"and passed {indep_passed} independent non-homepage check(s) ({reg_passed}/{reg_total} total)."
                )

            await evidence_mgr.store_json(
                investigation.id,
                "recovery",
                "candidate_matrix",
                f"Browser candidate verification matrix ({cand_sha[:10]})",
                "browser_recovery",
                f"candidate_{cand_sha[:8]}_matrix.json",
                {
                    "candidate_commit": cand_sha,
                    "current_commit": current_commit,
                    "suite_type": "browser_tests",
                    "canonical_suite_digest": suite_digest,
                    "repro_fixed": repro_fixed,
                    "health_ok": health_ok,
                    "regression_passed": reg_passed,
                    "regression_failed": reg_failed,
                    "regression_total": reg_total,
                    "independent_regression_count": indep_passed,
                    "missing_coverage": missing_cov,
                    "eligible_for_approval": cand.eligible_for_approval,
                    "evidence_digest": digest,
                    "matrix": matrix,
                },
            )
            evaluated.append(cand)
            if cand.eligible_for_approval and nearest_safe is None:
                nearest_safe = cand
                break
            # Early abort if 2 consecutive candidate revisions fail strictly from the same browser automation/timeout error
            if not cand.eligible_for_approval and after_results:
                fail_cats = [
                    classify_browser_failure(r.get("actual_summary"))
                    for r in after_results.values()
                    if r.get("status") != "PASS"
                ]
                if fail_cats and all(fc in ("BROWSER_AUTOMATION_ERROR", "NAVIGATION_TIMEOUT") for fc in fail_cats):
                    revision_failure_cats.append({"commit": cand_sha, "failure_category": fail_cats[0]})
                    if is_shared_automation_failure(revision_failure_cats):
                        cand.block_reason = (
                            f"Aborted further candidate evaluation: consecutive revisions failed due to shared "
                            f"{fail_cats[0]} (not an application regression)."
                        )
                        break
        finally:
            if workspace_path:
                try:
                    await asyncio.to_thread(git.cleanup_workspace, workspace_path)
                except Exception:
                    pass

    if nearest_safe is not None:
        investigation.recovery_status = RecoveryStatus.AWAITING_APPROVAL
    elif evaluated and all(c.status == RecoveryStatus.INSUFFICIENT_REGRESSION_COVERAGE for c in evaluated):
        investigation.recovery_status = RecoveryStatus.INSUFFICIENT_REGRESSION_COVERAGE
    elif evaluated and any(c.status == RecoveryStatus.ROLLBACK_BLOCKED and (c.new_regressions or []) for c in evaluated):
        investigation.recovery_status = RecoveryStatus.ROLLBACK_BLOCKED
    elif evaluated:
        investigation.recovery_status = RecoveryStatus.NO_SAFE_CANDIDATE

    await db.flush()
    return evaluated, nearest_safe
