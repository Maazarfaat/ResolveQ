"""Comprehensive regression tests for candidate-specific conflict scoping,
isolated managed deployments, HEAD drift / ALREADY_AT_TARGET guards,
post-recovery failure restoration, and defect-vs-root-cause classification."""
from __future__ import annotations

import json
import subprocess
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.database import Base
from app.models.investigation import (
    Conflict,
    Finding,
    Investigation,
    InvestigationStatus,
    RecoveryCandidate,
    RecoveryResult,
    RecoveryStatus,
    Repository,
)
from app.services.conflict_engine import detect_recovery_conflicts
from app.services.evidence_manager import EvidenceManager
from app.services.git_service import GitService
from app.services.probe_engine import AssertionSpec, ProbeOutcome, ProbeSpec
from app.services.rollback_engine import (
    compute_candidate_digest,
    compute_canonical_suite_digest,
    execute_verified_rollback,
    find_blocking_conflicts_for_candidate,
    record_approval_decision,
)


def _make_git_repo(root: Path) -> tuple[str, str]:
    """Create a real 2-commit Git repo inside tmp_path. Returns (old_sha, new_sha)."""
    root.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "init", "-b", "main"], cwd=root, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "test@resolveq.local"], cwd=root, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.name", "ResolveQ Test"], cwd=root, check=True, capture_output=True)
    (root / "app.py").write_text("VALUE = 10\n", encoding="utf-8")
    subprocess.run(["git", "add", "."], cwd=root, check=True, capture_output=True)
    subprocess.run(["git", "commit", "-m", "v1 stable"], cwd=root, check=True, capture_output=True)
    old_sha = subprocess.run(["git", "rev-parse", "HEAD"], cwd=root, check=True, capture_output=True, text=True).stdout.strip()
    (root / "app.py").write_text("VALUE = 20\n", encoding="utf-8")
    subprocess.run(["git", "add", "."], cwd=root, check=True, capture_output=True)
    subprocess.run(["git", "commit", "-m", "v2 buggy"], cwd=root, check=True, capture_output=True)
    new_sha = subprocess.run(["git", "rev-parse", "HEAD"], cwd=root, check=True, capture_output=True, text=True).stdout.strip()
    return old_sha, new_sha


@pytest_asyncio.fixture
async def db_session(tmp_path: Path):
    db_file = tmp_path / "test_rollback.db"
    engine = create_async_engine(f"sqlite+aiosqlite:///{db_file.as_posix()}", future=True)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    maker = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    async with maker() as s:
        yield s
    await engine.dispose()


def _test_specs() -> list[ProbeSpec]:
    return [
        ProbeSpec(probe_id="health_check", name="Health", role="health", method="GET", path="/health"),
        ProbeSpec(
            probe_id="repro_1",
            name="Repro op",
            role="reproduction",
            method="POST",
            path="/op",
            payload={"qty": 10},
            expected_status=[200],
            assertions=[AssertionSpec(field="allocated", op="eq", value=10)],
        ),
        ProbeSpec(
            probe_id="val_reg_1",
            name="Reject zero qty",
            role="regression",
            method="POST",
            path="/op",
            payload={"qty": 0},
            expected_status=[400, 422],
            tags=["validation_regression"],
        ),
    ]


def _passing_matrix() -> list[dict]:
    return [
        {"probe_id": "health_check", "name": "Health", "before_status": "PASS", "after_status": "PASS", "after_outcome": "PASS", "outcome": "STABLE_PASS"},
        {"probe_id": "repro_1", "name": "Repro op", "before_status": "FAIL", "after_status": "PASS", "after_outcome": "PASS", "outcome": "FIXED"},
        {"probe_id": "val_reg_1", "name": "Reject zero qty", "before_status": "PASS", "after_status": "PASS", "after_outcome": "PASS", "outcome": "STABLE_PASS"},
    ]


async def _seed_inv_and_cand(
    db: AsyncSession,
    tmp_path: Path,
    *,
    old_sha: str,
    new_sha: str,
    repo_slug: str = "test-repo",
    inv_id: str | None = None,
) -> tuple[Investigation, RecoveryCandidate, list[ProbeSpec]]:
    specs = _test_specs()
    repo = Repository(name=repo_slug, source_type="demo_local", url_or_path=str(tmp_path / repo_slug))
    db.add(repo)
    await db.flush()
    inv = Investigation(
        **({"id": inv_id} if inv_id else {}),
        repository_id=repo.id,
        repo_slug=repo_slug,
        title="Test rollback scoping",
        incident_description="Allocating 10 returns 20 instead of 10.",
        expected_behavior="",
        status=InvestigationStatus.AWAITING_APPROVAL,
        recovery_status=RecoveryStatus.AWAITING_APPROVAL,
        current_commit_sha=new_sha,
        reproduced=True,
        reproduction_attempts=3,
        reproduction_failures=3,
        custom_probe_spec={"probes": [s.model_dump(mode="json") for s in specs]},
    )
    db.add(inv)
    await db.flush()

    matrix = _passing_matrix()
    digest = compute_candidate_digest(inv.id, old_sha, matrix)
    cand = RecoveryCandidate(
        investigation_id=inv.id,
        current_commit_sha=new_sha,
        candidate_commit_sha=old_sha,
        candidate_short_sha=old_sha[:10],
        candidate_tag="v1.0.0",
        status=RecoveryStatus.AWAITING_APPROVAL,
        repro_fixed=True,
        health_ok=True,
        regression_passed=3,
        regression_failed=0,
        regression_total=3,
        independent_regression_count=1,
        comparison_matrix=matrix,
        evidence_digest=digest,
        eligible_for_approval=True,
    )
    db.add(cand)
    await db.flush()

    ev_mgr = EvidenceManager(db)
    ev_mgr.root = tmp_path / "evidence"
    ev_mgr.root.mkdir(parents=True, exist_ok=True)
    await ev_mgr.store_json(
        inv.id,
        "recovery",
        "candidate_matrix",
        f"Candidate matrix ({old_sha[:10]})",
        "rollback_engine",
        f"candidate_{old_sha[:8]}_matrix.json",
        {"canonical_suite_digest": compute_canonical_suite_digest(specs), "matrix": matrix},
    )
    await db.commit()
    return inv, cand, specs


@pytest.mark.asyncio
async def test_rejected_candidate_conflict_does_not_block_safe_candidate(db_session, tmp_path):
    old_sha, new_sha = _make_git_repo(tmp_path / "repo")
    inv, safe_cand, _ = await _seed_inv_and_cand(db_session, tmp_path, old_sha=old_sha, new_sha=new_sha)

    rejected_sha = "8bb2d691597085d9aff4860b658cbcae87fb529c"
    rc = detect_recovery_conflicts(
        repro_fixed=True,
        new_regressions=[{"probe_id": "val_reg_1"}],
        candidate_commit=rejected_sha,
        candidate_id="other-cand-id",
    )[0]
    db_session.add(Conflict(
        investigation_id=inv.id,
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
    await db_session.commit()

    # Safe candidate is NOT blocked by rejected candidate's conflict
    blocking_safe = await find_blocking_conflicts_for_candidate(
        db_session, investigation_id=inv.id, candidate_id=safe_cand.id, candidate_commit_sha=old_sha
    )
    assert blocking_safe == []

    # Rejected candidate IS blocked by its own conflict!
    blocking_rej = await find_blocking_conflicts_for_candidate(
        db_session, investigation_id=inv.id, candidate_id="other-cand-id", candidate_commit_sha=rejected_sha
    )
    assert len(blocking_rej) == 1
    assert blocking_rej[0].resolved_at is None  # Unresolved conflict must NOT have resolved_at!


@pytest.mark.asyncio
async def test_selected_candidate_critical_conflict_blocks_approval(db_session, tmp_path):
    old_sha, new_sha = _make_git_repo(tmp_path / "repo")
    inv, safe_cand, _ = await _seed_inv_and_cand(db_session, tmp_path, old_sha=old_sha, new_sha=new_sha)
    db_session.add(Conflict(
        investigation_id=inv.id,
        conflict_type="FIX_VS_REGRESSION_CONFLICT",
        title="Own regression",
        description="Belongs to selected candidate",
        impact="CRITICAL",
        resolution_status="ESCALATED_TO_HUMAN",
        scope="CANDIDATE",
        candidate_id=safe_cand.id,
        candidate_commit_sha=old_sha,
    ))
    await db_session.commit()

    with pytest.raises(ValueError, match="unresolved blocking conflict"):
        await record_approval_decision(db_session, investigation=inv, candidate=safe_cand, decision="APPROVED", approver_name="ops", comment="try")


@pytest.mark.asyncio
async def test_investigation_wide_and_unknown_ownership_conflicts_fail_closed(db_session, tmp_path):
    old_sha, new_sha = _make_git_repo(tmp_path / "repo")
    inv, safe_cand, _ = await _seed_inv_and_cand(db_session, tmp_path, old_sha=old_sha, new_sha=new_sha)

    # Case A: investigation-wide CRITICAL conflict
    c1 = Conflict(
        investigation_id=inv.id,
        conflict_type="LOG_VS_TRACE_CONTRADICTION",
        title="Global conflict",
        description="Affects whole investigation",
        impact="HIGH",
        resolution_status="ESCALATED_TO_HUMAN",
        scope="INVESTIGATION",
    )
    db_session.add(c1)
    await db_session.commit()
    assert len(await find_blocking_conflicts_for_candidate(db_session, investigation_id=inv.id, candidate_id=safe_cand.id, candidate_commit_sha=old_sha)) == 1

    # Case B: CANDIDATE scope with missing/unknown ownership -> MUST fail closed!
    c1.resolution_status = "RESOLVED"
    db_session.add(Conflict(
        investigation_id=inv.id,
        conflict_type="FIX_VS_REGRESSION_CONFLICT",
        title="Legacy unknown owner",
        description="No candidate id or sha attached",
        impact="CRITICAL",
        resolution_status="ESCALATED_TO_HUMAN",
        scope="CANDIDATE",
        candidate_id=None,
        candidate_commit_sha=None,
    ))
    await db_session.commit()
    assert len(await find_blocking_conflicts_for_candidate(db_session, investigation_id=inv.id, candidate_id=safe_cand.id, candidate_commit_sha=old_sha)) == 1


@pytest.mark.asyncio
async def test_isolated_deployments_drift_already_at_target_duplicate_and_source_preserved(db_session, tmp_path):
    src_repo = tmp_path / "src_repo"
    old_sha, new_sha = _make_git_repo(src_repo)
    managed_root = tmp_path / "managed_deploy"
    ws_root = tmp_path / "workspaces"
    ev_root = tmp_path / "evidence"
    managed_root.mkdir()
    ws_root.mkdir()

    git = GitService()
    git.managed_deploy_dir = managed_root
    git.workspaces_dir = ws_root

    # 1. Two independent simultaneous investigations get isolated managed deployments
    d1 = git.initialize_managed_deployment("inv-app", "inv-aaaa-1111", src_repo, new_sha)
    d2 = git.initialize_managed_deployment("inv-app", "inv-bbbb-2222", src_repo, new_sha)
    assert d1["deploy_path"] != d2["deploy_path"]
    assert d1["head_commit"] == new_sha and d2["head_commit"] == new_sha

    # Rollback inv-1 without touching inv-2 OR source repo!
    ap1 = git.apply_managed_rollback("inv-app", src_repo, old_sha, investigation_id="inv-aaaa-1111", expected_current_commit=new_sha)
    assert ap1["head_changed"] is True and ap1["verified_match"] is True
    assert git.get_head_commit(d2["deploy_path"]) == new_sha
    assert git.get_head_commit(src_repo) == new_sha

    # 2. ALREADY_AT_TARGET explicitly detected (no-op never reported as rollback success!)
    ap_same = git.apply_managed_rollback("inv-app", src_repo, old_sha, investigation_id="inv-aaaa-1111", expected_current_commit=old_sha)
    assert ap_same["already_at_target"] is True and ap_same["head_changed"] is False

    # 3. HEAD drift detected before applying any Git change!
    ap_drift = git.apply_managed_rollback("inv-app", src_repo, old_sha, investigation_id="inv-aaaa-1111", expected_current_commit=new_sha)
    assert ap_drift["already_at_target"] is True  # already at target takes precedence cleanly
    # Create a 3rd commit in d2 to simulate genuine unexpected drift
    d2_path = Path(d2["deploy_path"])
    (d2_path / "drift.txt").write_text("drift\n", encoding="utf-8")
    subprocess.run(["git", "add", "."], cwd=d2_path, check=True, capture_output=True)
    subprocess.run(["git", "commit", "-m", "drift"], cwd=d2_path, check=True, capture_output=True)
    drift_res = git.apply_managed_rollback("inv-app", src_repo, old_sha, investigation_id="inv-bbbb-2222", expected_current_commit=new_sha)
    assert drift_res["drift_detected"] is True and drift_res["head_changed"] is False
    # Original source repo remains completely untouched!
    assert git.get_head_commit(src_repo) == new_sha


@pytest.mark.asyncio
async def test_failed_post_recovery_verification_restores_previous_head_and_blocks_duplicate(db_session, tmp_path):
    src_repo = tmp_path / "demo_src"
    old_sha, new_sha = _make_git_repo(src_repo)
    inv, cand, specs = await _seed_inv_and_cand(db_session, tmp_path, old_sha=old_sha, new_sha=new_sha, repo_slug="demo-app", inv_id="inv-fail-post")
    await record_approval_decision(db_session, investigation=inv, candidate=cand, decision="APPROVED", approver_name="reviewer", comment="Approved for test")
    await db_session.commit()

    managed_root = tmp_path / "managed_deploy"
    ws_root = tmp_path / "workspaces"
    ev_root = tmp_path / "evidence"
    managed_root.mkdir()
    ws_root.mkdir()

    def _make_git(*a, **kw):
        g = GitService()
        g.managed_deploy_dir = managed_root
        g.workspaces_dir = ws_root
        g.resolve_source_path = lambda slug: ("demo_local", src_repo)
        return g

    failing_post = {
        "health_check": {"probe_id": "health_check", "name": "Health", "method": "GET", "endpoint": "/health", "status": "PASS", "outcome": "PASS", "http_status": 200},
        "repro_1": {"probe_id": "repro_1", "name": "Repro", "method": "POST", "endpoint": "/op", "status": "FAIL", "outcome": "ASSERTION_FAILED", "http_status": 200},
        "val_reg_1": {"probe_id": "val_reg_1", "name": "Guard", "method": "POST", "endpoint": "/op", "status": "PASS", "outcome": "PASS", "http_status": 400},
    }

    with (
        patch("app.services.rollback_engine.GitService", side_effect=_make_git),
        patch("app.services.rollback_engine.EvidenceManager") as mock_ev_cls,
        patch("app.services.rollback_engine.SandboxManager"),
        patch("app.services.rollback_engine._run_specs_in_container", new=AsyncMock(return_value=(failing_post, True, "1.0.0", "fake-cid"))),
    ):
        real_ev = EvidenceManager(db_session)
        real_ev.root = ev_root
        mock_ev_cls.return_value = real_ev

        res = await execute_verified_rollback(db_session, investigation=inv, candidate=cand, regression_specs=specs, repro_probe_ids=["repro_1"])
        assert res.status == RecoveryStatus.POST_RECOVERY_FAILED
        assert res.restored_on_failure is True
        assert res.deployment_before_sha == new_sha
        assert res.deployment_after_sha == new_sha  # Safely restored back!
        # Original source repository untouched
        assert GitService().get_head_commit(src_repo) == new_sha

        # Now simulate a successful rollback and verify duplicate execution is blocked
        cand.status = RecoveryStatus.APPROVED
        cand.eligible_for_approval = True
        passing_post = {
            k: {**v, "status": "PASS", "outcome": "PASS"} for k, v in failing_post.items()
        }
        with patch("app.services.rollback_engine._run_specs_in_container", new=AsyncMock(return_value=(passing_post, True, "1.0.0", "fake-cid-2"))):
            ok_res = await execute_verified_rollback(db_session, investigation=inv, candidate=cand, regression_specs=specs, repro_probe_ids=["repro_1"])
            assert ok_res.status == RecoveryStatus.ROLLBACK_SUCCESSFUL
            assert ok_res.deployment_before_sha == new_sha
            assert ok_res.deployment_after_sha == old_sha
            with pytest.raises(ValueError, match="Duplicate recovery execution blocked"):
                await execute_verified_rollback(db_session, investigation=inv, candidate=cand, regression_specs=specs, repro_probe_ids=["repro_1"])


def test_confirmed_observable_defect_separated_from_inconclusive_root_cause():
    f = Finding(
        investigation_id="x",
        title="Double deduction observed",
        source="multi_agent_investigation",
        verification_status="CONFIRMED",
        root_cause_status="INCONCLUSIVE_ROOT_CAUSE",
        reproduction_status="reproduced",
        reproduction_count=3,
        reproduction_total=3,
    )
    assert f.verification_status == "CONFIRMED"
    assert f.root_cause_status == "INCONCLUSIVE_ROOT_CAUSE"
