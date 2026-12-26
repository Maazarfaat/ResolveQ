"""Phase 9.1 automated tests: Hardened rollback pre-execution revalidation.

Covers all 8 required isolated disposable test scenarios without touching any
real repository, evidence store, database, or Docker container:
1. Modified verification matrix after approval
2. Missing evidence file on disk
3. Modified evidence file on disk (SHA-256 mismatch)
4. Invalid custom verification probe (must not be silently swallowed)
5. Changed mandatory regression suite
6. Stale approval (commit mismatch / already invalidated)
7. Duplicate recovery execution
8. Valid unchanged approval with successful post-recovery verification (real temp Git rollback)
"""
from __future__ import annotations

import asyncio
import json
import subprocess
from pathlib import Path
from unittest.mock import patch

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.config import settings
from app.database import Base
from app.models.investigation import (
    AuditEvent,
    Conflict,
    Evidence,
    Investigation,
    InvestigationStatus,
    RecoveryApproval,
    RecoveryCandidate,
    RecoveryResult,
    RecoveryStatus,
    Repository,
)
from app.services.evidence_manager import EvidenceManager
from app.services.probe_engine import ProbeOutcome
from app.services.rollback_engine import compute_candidate_digest, execute_verified_rollback


def _make_git_repo(repo_dir: Path) -> tuple[str, str]:
    """Create a real 2-commit disposable Git repo and return (old_sha, head_sha)."""
    repo_dir.mkdir(parents=True, exist_ok=True)
    def _git(*args: str) -> str:
        res = subprocess.run(
            ["git", *args],
            cwd=str(repo_dir),
            check=True,
            capture_output=True,
            text=True,
        )
        return res.stdout.strip()

    _git("init")
    _git("config", "user.email", "test@resolveq.local")
    _git("config", "user.name", "ResolveQ Test")
    (repo_dir / "app.py").write_text("VALUE = 100\n", encoding="utf-8")
    _git("add", ".")
    _git("commit", "-m", "v1.0.0 stable")
    old_sha = _git("rev-parse", "HEAD")

    (repo_dir / "app.py").write_text("VALUE = 999\n", encoding="utf-8")
    _git("add", ".")
    _git("commit", "-m", "v1.1.0 buggy")
    head_sha = _git("rev-parse", "HEAD")
    return old_sha, head_sha


def _default_custom_probes() -> dict:
    return {
        "probes": [
            {
                "probe_id": "repro_calc",
                "name": "Reproduction calculation check",
                "role": "reproduction",
                "method": "GET",
                "path": "/calc",
                "expected_status": [200],
                "assertions": [{"field": "value", "op": "eq", "value": 100}],
            },
            {
                "probe_id": "reg_items",
                "name": "Independent items listing regression",
                "role": "regression",
                "method": "GET",
                "path": "/items",
                "expected_status": [200],
                "assertions": [{"field": "ok", "op": "eq", "value": True}],
            },
        ]
    }


def _default_matrix() -> list[dict]:
    return [
        {
            "probe_id": "health_check",
            "name": "Application Health",
            "before_status": "PASS",
            "after_status": "PASS",
            "before_outcome": ProbeOutcome.PASS.value,
            "after_outcome": ProbeOutcome.PASS.value,
            "outcome": "STABLE_PASS",
        },
        {
            "probe_id": "repro_calc",
            "name": "Reproduction calculation check",
            "before_status": "FAIL",
            "after_status": "PASS",
            "before_outcome": ProbeOutcome.ASSERTION_FAILED.value,
            "after_outcome": ProbeOutcome.PASS.value,
            "outcome": "FIXED",
        },
        {
            "probe_id": "reg_items",
            "name": "Independent items listing regression",
            "before_status": "PASS",
            "after_status": "PASS",
            "before_outcome": ProbeOutcome.PASS.value,
            "after_outcome": ProbeOutcome.PASS.value,
            "outcome": "STABLE_PASS",
        },
    ]


class _FakeSandbox:
    def __init__(self, control, investigation_id):
        self.control = control
        self.investigation_id = investigation_id

    def cleanup(self):
        return None


def _run_with_env(tmp_path: Path, monkeypatch, scenario_fn):
    """Run an async scenario against an isolated SQLite DB, evidence dir, and Git repo."""
    ev_dir = tmp_path / "evidence"
    repo_root = tmp_path / "repos"
    deploy_root = tmp_path / "managed_deploy"
    ev_dir.mkdir(parents=True, exist_ok=True)
    repo_root.mkdir(parents=True, exist_ok=True)
    deploy_root.mkdir(parents=True, exist_ok=True)

    old_sha, head_sha = _make_git_repo(repo_root / "sample-app")

    monkeypatch.setattr(settings, "evidence_dir", str(ev_dir))
    monkeypatch.setattr(settings, "demo_repo_dir", str(repo_root))
    monkeypatch.setattr(settings, "managed_deploy_dir", str(deploy_root))

    async def _runner():
        db_path = tmp_path / "test_phase9_1.db"
        engine = create_async_engine(f"sqlite+aiosqlite:///{db_path.as_posix()}", future=True)
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        session_maker = async_sessionmaker(engine, expire_on_commit=False)

        async with session_maker() as db:
            repo = Repository(
                id="repo-p91-test",
                name="sample-app",
                source_type="demo_local",
                url_or_path=str(repo_root / "sample-app"),
                default_branch="main",
                detected_framework="fastapi",
                detected_language="python",
                is_approved=True,
            )
            db.add(repo)
            await db.flush()

            matrix = _default_matrix()
            inv = Investigation(
                id="inv-p91-test",
                repository_id=repo.id,
                title="Phase 9.1 test incident",
                repo_slug="sample-app",
                profile_id=None,
                custom_probe_spec=_default_custom_probes(),
                incident_description="Value returned 999 instead of 100",
                expected_behavior="Return 100",
                status=InvestigationStatus.AWAITING_APPROVAL,
                recovery_status=RecoveryStatus.APPROVED,
                current_commit_sha=head_sha,
            )
            db.add(inv)
            await db.flush()

            digest = compute_candidate_digest(inv.id, old_sha, matrix)
            cand = RecoveryCandidate(
                id="cand-p91-test",
                investigation_id=inv.id,
                current_commit_sha=head_sha,
                candidate_commit_sha=old_sha,
                candidate_short_sha=old_sha[:10],
                candidate_tag="v1.0.0",
                candidate_message="v1.0.0 stable",
                status=RecoveryStatus.APPROVED,
                repro_fixed=True,
                health_ok=True,
                regression_passed=3,
                regression_failed=0,
                regression_total=3,
                independent_regression_count=1,
                eligible_for_approval=True,
                comparison_matrix=matrix,
                evidence_digest=digest,
            )
            db.add(cand)
            await db.flush()

            approval = RecoveryApproval(
                id="appr-p91-test",
                investigation_id=inv.id,
                candidate_id=cand.id,
                bound_commit_sha=old_sha,
                bound_evidence_digest=digest,
                decision="APPROVED",
                approver_name="qa-reviewer",
                comment="Verified in isolated test",
                is_valid=True,
            )
            db.add(approval)
            await db.flush()

            ev_mgr = EvidenceManager(db, root=ev_dir)
            ev_row = await ev_mgr.store_json(
                inv.id,
                "recovery",
                "candidate_matrix",
                "Candidate Matrix Evidence",
                "rollback_engine",
                "candidate_matrix.json",
                {"digest": digest, "matrix": matrix},
            )
            await db.commit()

            ctx = {
                "db": db,
                "inv": inv,
                "cand": cand,
                "approval": approval,
                "ev_row": ev_row,
                "ev_dir": ev_dir,
                "repo_root": repo_root,
                "deploy_root": deploy_root,
                "old_sha": old_sha,
                "head_sha": head_sha,
            }
            await scenario_fn(ctx)

        await engine.dispose()

    asyncio.run(_runner())


def test_1_modified_verification_matrix_after_approval_is_blocked(tmp_path: Path, monkeypatch):
    async def scenario(ctx):
        # Tamper with persisted comparison_matrix while leaving stored digests equal
        tampered = list(ctx["cand"].comparison_matrix)
        tampered[1] = {**tampered[1], "after_status": "FAIL", "outcome": "STILL_FAILING"}
        ctx["cand"].comparison_matrix = tampered
        await ctx["db"].commit()

        with pytest.raises(PermissionError, match="recomputed verification matrix digest"):
            await execute_verified_rollback(ctx["db"], investigation=ctx["inv"], candidate=ctx["cand"])

        await ctx["db"].refresh(ctx["approval"])
        assert ctx["approval"].is_valid is False
        assert "modified after approval" in (ctx["approval"].invalidated_reason or "").lower()
        assert not (ctx["deploy_root"] / "sample-app").exists()

    _run_with_env(tmp_path, monkeypatch, scenario)


def test_2_missing_evidence_file_blocks_rollback(tmp_path: Path, monkeypatch):
    async def scenario(ctx):
        ev_file = ctx["ev_dir"] / ctx["ev_row"].rel_path
        ev_file.unlink()

        with pytest.raises(PermissionError, match="evidence file"):
            await execute_verified_rollback(ctx["db"], investigation=ctx["inv"], candidate=ctx["cand"])

        await ctx["db"].refresh(ctx["approval"])
        assert ctx["approval"].is_valid is False
        assert "missing" in (ctx["approval"].invalidated_reason or "").lower()
        assert not (ctx["deploy_root"] / "sample-app").exists()

    _run_with_env(tmp_path, monkeypatch, scenario)


def test_3_modified_evidence_file_blocks_rollback(tmp_path: Path, monkeypatch):
    async def scenario(ctx):
        ev_file = ctx["ev_dir"] / ctx["ev_row"].rel_path
        ev_file.write_text(json.dumps({"tampered": True}), encoding="utf-8")

        with pytest.raises(PermissionError, match="evidence file"):
            await execute_verified_rollback(ctx["db"], investigation=ctx["inv"], candidate=ctx["cand"])

        await ctx["db"].refresh(ctx["approval"])
        assert ctx["approval"].is_valid is False
        assert "integrity" in (ctx["approval"].invalidated_reason or "").lower()
        assert not (ctx["deploy_root"] / "sample-app").exists()

    _run_with_env(tmp_path, monkeypatch, scenario)


def test_4_invalid_custom_verification_probe_blocks_rollback(tmp_path: Path, monkeypatch):
    async def scenario(ctx):
        # Must NOT silently ignore invalid custom_probe_spec exceptions!
        ctx["inv"].custom_probe_spec = {"probes": [{"probe_id": "broken", "method": "DROP_TABLE"}]}
        await ctx["db"].commit()

        with pytest.raises(PermissionError, match="invalid custom verification probe"):
            await execute_verified_rollback(ctx["db"], investigation=ctx["inv"], candidate=ctx["cand"])

        await ctx["db"].refresh(ctx["approval"])
        assert ctx["approval"].is_valid is False
        assert "reconstruction failed" in (ctx["approval"].invalidated_reason or "").lower()
        assert not (ctx["deploy_root"] / "sample-app").exists()

    _run_with_env(tmp_path, monkeypatch, scenario)


def test_5_changed_mandatory_regression_suite_blocks_rollback(tmp_path: Path, monkeypatch):
    async def scenario(ctx):
        # Add an extra regression check that wasn't part of the approved matrix
        updated = _default_custom_probes()
        updated["probes"].append({
            "probe_id": "reg_extra_new",
            "name": "Newly added unapproved regression check",
            "role": "regression",
            "method": "GET",
            "path": "/extra",
            "expected_status": [200],
        })
        ctx["inv"].custom_probe_spec = updated
        await ctx["db"].commit()

        with pytest.raises(PermissionError, match="mandatory verification suite"):
            await execute_verified_rollback(ctx["db"], investigation=ctx["inv"], candidate=ctx["cand"])

        await ctx["db"].refresh(ctx["approval"])
        assert ctx["approval"].is_valid is False
        assert "suite changed" in (ctx["approval"].invalidated_reason or "").lower()
        assert not (ctx["deploy_root"] / "sample-app").exists()

    _run_with_env(tmp_path, monkeypatch, scenario)


def test_6_stale_approval_commit_mismatch_is_invalidated_and_blocked(tmp_path: Path, monkeypatch):
    async def scenario(ctx):
        ctx["approval"].bound_commit_sha = "0" * 40
        await ctx["db"].commit()

        with pytest.raises(PermissionError, match="commit SHA mismatch"):
            await execute_verified_rollback(ctx["db"], investigation=ctx["inv"], candidate=ctx["cand"])

        await ctx["db"].refresh(ctx["approval"])
        assert ctx["approval"].is_valid is False
        audit_rows = (
            await ctx["db"].execute(
                select(AuditEvent).where(
                    AuditEvent.investigation_id == ctx["inv"].id,
                    AuditEvent.event_type == "approval_invalidated",
                )
            )
        ).scalars().all()
        assert len(audit_rows) == 1
        assert not (ctx["deploy_root"] / "sample-app").exists()

    _run_with_env(tmp_path, monkeypatch, scenario)


def test_7_duplicate_recovery_execution_is_blocked(tmp_path: Path, monkeypatch):
    async def scenario(ctx):
        ctx["db"].add(RecoveryResult(
            investigation_id=ctx["inv"].id,
            candidate_id=ctx["cand"].id,
            approval_id=ctx["approval"].id,
            status=RecoveryStatus.ROLLBACK_SUCCESSFUL,
            previous_commit_sha=ctx["head_sha"],
            restored_commit_sha=ctx["old_sha"],
            deploy_path=str(ctx["deploy_root"] / "sample-app"),
            post_health_ok=True,
            post_repro_fixed=True,
            post_regression_passed=3,
            post_regression_total=3,
            summary="Already rolled back",
        ))
        ctx["cand"].status = RecoveryStatus.ROLLBACK_SUCCESSFUL
        await ctx["db"].commit()

        with pytest.raises(ValueError, match="Duplicate recovery execution blocked"):
            await execute_verified_rollback(ctx["db"], investigation=ctx["inv"], candidate=ctx["cand"])

    _run_with_env(tmp_path, monkeypatch, scenario)


def test_8_valid_unchanged_approval_executes_rollback_and_post_verification(tmp_path: Path, monkeypatch):
    async def _fake_run_specs(sandbox, workspace_path, role, control, specs, version_path="/version"):
        results = {}
        for s in specs:
            results[s.probe_id] = {
                "probe_id": s.probe_id,
                "name": s.name,
                "status": "PASS",
                "outcome": ProbeOutcome.PASS.value,
                "method": s.method,
                "endpoint": s.path,
                "http_status": 200,
                "request_payload": None,
                "expected_summary": "HTTP 200",
                "actual_summary": "HTTP 200 — verified",
                "response_body": {"ok": True, "value": 100},
                "assertion_details": [],
                "duration_ms": 12.5,
            }
        return results, True, "1.0.0", "fake-container"

    async def scenario(ctx):
        with (
            patch("app.services.rollback_engine.SandboxManager", _FakeSandbox),
            patch("app.services.rollback_engine._run_specs_in_container", _fake_run_specs),
        ):
            rec = await execute_verified_rollback(
                ctx["db"], investigation=ctx["inv"], candidate=ctx["cand"]
            )

        assert rec.status == RecoveryStatus.ROLLBACK_SUCCESSFUL
        assert rec.restored_commit_sha == ctx["old_sha"]
        assert rec.post_health_ok is True
        assert rec.post_repro_fixed is True
        assert rec.post_regression_passed == 3
        assert rec.post_regression_total == 3

        # Isolated per-investigation managed deploy copy must now be at old_sha (VALUE = 100),
        # while source repo stays at head_sha (VALUE = 999)!
        deploy_dir = Path(rec.deploy_path)
        assert deploy_dir.is_relative_to(ctx["deploy_root"])
        assert deploy_dir.name.startswith("sample-app__")
        assert (deploy_dir / "app.py").read_text(encoding="utf-8").strip() == "VALUE = 100"
        assert (ctx["repo_root"] / "sample-app" / "app.py").read_text(encoding="utf-8").strip() == "VALUE = 999"

        await ctx["db"].refresh(ctx["inv"])
        await ctx["db"].refresh(ctx["cand"])
        assert ctx["inv"].status == InvestigationStatus.COMPLETED
        assert ctx["cand"].status == RecoveryStatus.ROLLBACK_SUCCESSFUL

        # Post-recovery evidence file should also be stored and checksum-valid
        post_ev = (
            await ctx["db"].execute(
                select(Evidence).where(
                    Evidence.investigation_id == ctx["inv"].id,
                    Evidence.phase == "post_recovery",
                )
            )
        ).scalars().first()
        assert post_ev is not None
        assert EvidenceManager(ctx["db"], root=ctx["ev_dir"]).verify_row(post_ev)["valid"] is True

    _run_with_env(tmp_path, monkeypatch, scenario)
