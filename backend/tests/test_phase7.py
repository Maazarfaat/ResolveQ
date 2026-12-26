"""Phase 7 tests: report sanitization/PDF mode, duplicate probe rejection, and real Docker orphan recovery (7H)."""
from __future__ import annotations

import asyncio
import uuid
from datetime import datetime, timezone

import pytest

from app.api.investigations import CustomProbeInput
from app.services.report_generator import InvestigationReportGenerator


def test_pdf_html_report_redacts_local_paths_and_contains_sections():
    bundle = {
        "investigation": {
            "id": "rep-12345678",
            "title": "Sample Incident",
            "repo_slug": "inventory-manager-app",
            "current_commit_sha": "abcdef1234567890",
            "status": "COMPLETED",
            "recovery_status": "ROLLBACK_SUCCESSFUL",
            "incident_description": "Error reading C:\\Users\\secret\\file.py",
            "expected_behavior": "Should return 40",
            "reproduced": True,
            "reproduction_attempts": 3,
            "reproduction_failures": 3,
            "diagnosis_summary": "Verified stock doubling.",
            "unresolved_conflicts": 0,
            "verification_audit": {"duplicate_observations_filtered": 2, "unresolved_conflict_count": 0},
        },
        "agents": [{"agent_name": "reproduction_agent", "agent_role": "Repro", "status": "COMPLETED", "used_real_llm": True, "model_used": "qwen2.5-coder:3b", "decision_summary": "Reproduced", "duration_ms": 1200}],
        "hypotheses": [{"code": "H1", "title": "Double Deduction", "causal_claim": "x*2", "status": "SUPPORTED", "decision_rationale": "Matched", "supporting_evidence": [{}], "contradicting_evidence": [], "evidence_score": 0.667}],
        "conflicts": [],
        "test_results": [{"name": "Alloc", "http_method": "POST", "endpoint": "/allocate", "outcome": "ASSERTION_FAILED", "actual_summary": "got 30", "phase": "reproduction"}],
        "recovery_candidates": [{"candidate_short_sha": "c7cf8228", "candidate_tag": "v1.0.0", "status": "ROLLBACK_SUCCESSFUL", "verification_summary": "Safe", "independent_regression_count": 2, "regression_passed": 4, "regression_total": 4, "evidence_digest": "abcd1234", "comparison_matrix": []}],
        "recovery_approvals": [{"decision": "APPROVED", "approver_name": "alice", "bound_commit_sha": "c7cf822809", "comment": "ok", "decided_at": "2026-12-25T10:00:00Z"}],
        "recovery_results": [{"status": "ROLLBACK_SUCCESSFUL", "previous_commit_sha": "c797359", "restored_commit_sha": "c7cf822", "deploy_path": "C:\\Users\\secret\\deploy\\inv", "post_regression_passed": 4, "post_regression_total": 4, "summary": "Restored OK"}],
        "evidence": [{"title": "repro.json", "kind": "probe_result", "sha256": "deadbeef1234567890", "integrity": {"valid": True}}],
        "evidence_matrix": {"is_legacy_matrix": True, "columns": [], "rows": []},
        "timing_breakdown": {"active_duration_ms": 5000, "ai_inference_duration_ms": 3000, "approval_wait_duration_ms": 1000, "recovery_verify_duration_ms": 1500},
    }
    rep_json = InvestigationReportGenerator.generate_json(bundle)
    assert rep_json["recovery_results"][0]["deploy_path"] == "managed_deploy/inventory-manager-app"

    html_out = InvestigationReportGenerator.generate_html(rep_json, auto_print=True)
    assert "C:\\Users\\secret" not in html_out
    assert "&lt;local-path-redacted&gt;" in html_out
    assert "Detailed evidence matrix unavailable for legacy run" in html_out
    assert "Hypothesis vs. Evidence Matrix" in html_out
    assert "Human Approval Audit" in html_out
    assert "Remaining Uncertainty" in html_out
    assert "@media print" in html_out
    assert "window.print()" in html_out


def test_duplicate_probe_input_schema_accepts_name_and_query():
    p = CustomProbeInput(
        name="Catalog read",
        method="GET",
        path="/items",
        query={"active": True},
        expected_status=200,
        expected_response={"db_connected": True},
    )
    assert p.name == "Catalog read"
    assert p.query == {"active": True}


def test_phase7h_real_docker_orphan_reconciliation():
    """Real Docker disposable integration test (skips cleanly if Docker daemon is offline)."""
    import docker
    try:
        client = docker.from_env(timeout=20)
        client.ping()
    except Exception as exc:
        pytest.skip(f"Docker daemon not available: {exc}")

    from sqlalchemy import delete, select
    from app.database import async_session, init_db
    from app.models.investigation import AuditEvent, Investigation, InvestigationStatus, Repository
    from app.worker.control import RunControl, controls
    from app.worker.recovery import recover_interrupted_investigations

    dead_id = f"p7h-dead-{uuid.uuid4().hex[:8]}"
    active_id = f"p7h-act-{uuid.uuid4().hex[:8]}"
    repo_id = f"p7h-repo-{uuid.uuid4().hex[:8]}"
    suffix = uuid.uuid4().hex[:6]
    c_dead = c_active = c_unrel = None

    try:
        img = "resolveq-sandbox-python:latest"
        c_dead = client.containers.create(
            img, name=f"p7h-orphan-{suffix}", command=["sh", "-c", "sleep 120"],
            user="10001:10001", labels={"resolveq.managed": "true", "resolveq.investigation_id": dead_id},
        )
        c_dead.start()
        c_active = client.containers.create(
            img, name=f"p7h-active-{suffix}", command=["sh", "-c", "sleep 120"],
            user="10001:10001", labels={"resolveq.managed": "true", "resolveq.investigation_id": active_id},
        )
        c_active.start()
        c_unrel = client.containers.create(
            img, name=f"p7h-unrel-{suffix}", command=["sh", "-c", "sleep 120"],
            user="10001:10001", labels={"app": "unrelated-test"},
        )
        c_unrel.start()

        controls[active_id] = RunControl(60.0)

        async def _run():
            await init_db()
            async with async_session() as db:
                db.add(Repository(id=repo_id, name=f"p7h-{suffix}", source_type="demo_local", url_or_path="demo"))
                db.add(Investigation(
                    id=dead_id, repository_id=repo_id, repo_slug="demo", title="P7H Dead",
                    incident_description="test", expected_behavior="test",
                    status=InvestigationStatus.EXPERIMENTING, started_at=datetime.now(timezone.utc),
                ))
                db.add(Investigation(
                    id=active_id, repository_id=repo_id, repo_slug="demo", title="P7H Active",
                    incident_description="test", expected_behavior="test",
                    status=InvestigationStatus.EXPERIMENTING, started_at=datetime.now(timezone.utc),
                ))
                await db.commit()

            summary = await recover_interrupted_investigations()
            assert summary["reconciled_investigations"] >= 1
            assert summary["orphans_removed"] >= 1
            assert summary["skipped_active"] >= 1

            async with async_session() as db:
                dead_row = await db.get(Investigation, dead_id)
                act_row = await db.get(Investigation, active_id)
                assert dead_row.status == InvestigationStatus.FAILED
                assert dead_row.sandbox_status == "CLEANED_UP"
                assert dead_row.finished_at is not None
                assert act_row.status == InvestigationStatus.EXPERIMENTING
                events = (await db.execute(select(AuditEvent).where(AuditEvent.investigation_id == dead_id))).scalars().all()
                assert any(e.event_type == "interrupted_recovery" for e in events)
                # Clean isolated test rows
                await db.execute(delete(AuditEvent).where(AuditEvent.investigation_id.in_([dead_id, active_id])))
                await db.execute(delete(Investigation).where(Investigation.id.in_([dead_id, active_id])))
                await db.execute(delete(Repository).where(Repository.id == repo_id))
                await db.commit()

        asyncio.run(_run())

        # Verify actual Docker states
        with pytest.raises(docker.errors.NotFound):
            client.containers.get(c_dead.id)
        c_active.reload()
        assert c_active.status == "running"
        c_unrel.reload()
        assert c_unrel.status == "running"
    finally:
        controls.pop(active_id, None)
        for c in (c_dead, c_active, c_unrel):
            if c is not None:
                try:
                    c.remove(force=True, v=True)
                except Exception:
                    pass
