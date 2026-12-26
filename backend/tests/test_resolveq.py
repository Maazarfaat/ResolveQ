"""Automated unit & integration test suite for ResolveQ.

Tests genuine core logic without mocking away bugs:
- Demo Git history integrity
- Deterministic probe evaluator
- Hypothesis Engine lifecycle & scoring
- Conflict Detection Engine (contradictory logs, outage hypothesis, flaky runs, fix-vs-regression)
- SHA-256 Evidence Manager & tamper detection
- Rollback approval binding & ineligible candidate blocking
- Report Generator JSON/HTML output
- FastAPI REST endpoints
"""
from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

import pytest
import pytest_asyncio
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.config import settings
from app.database import Base
from app.main import app
from app.models.investigation import (
    Hypothesis,
    Investigation,
    RecoveryCandidate,
    RecoveryStatus,
    Repository,
)
from app.services.conflict_engine import (
    detect_investigation_conflicts,
    detect_recovery_conflicts,
    resolve_conflict_after_reexecution,
)
from app.services.evidence_manager import EvidenceManager
from app.services.git_service import GitService
from app.services.hypothesis_engine import (
    compute_evidence_score,
    evaluate_hypothesis_against_probes,
    transition_hypothesis,
)
from app.services.probe_library import evaluate_probe
from app.services.project_detector import detect_project
from app.services.report_generator import InvestigationReportGenerator
from app.services.rollback_engine import (
    build_comparison_matrix,
    compute_candidate_digest,
    execute_verified_rollback,
    record_approval_decision,
)


def test_demo_repositories_have_genuine_git_history():
    git = GitService()
    repos = git.list_demo_repositories()
    by_id = {r["id"]: r for r in repos}
    assert "shop-stable-rollback" in by_id
    assert "shop-unsafe-candidate" in by_id
    assert by_id["shop-stable-rollback"]["commit_count"] >= 2
    assert by_id["shop-unsafe-candidate"]["commit_count"] >= 2

    stable_path = Path(by_id["shop-stable-rollback"]["url_or_path"])
    cfg = detect_project(stable_path)
    assert cfg.framework == "fastapi"
    assert cfg.language == "python"

    c0 = by_id["shop-stable-rollback"]["commits"][0]["commit_sha"]
    c1 = by_id["shop-stable-rollback"]["commits"][1]["commit_sha"]
    diff = git.get_diff(stable_path, c1, c0)
    assert "effective_rate = discount_rate * 2.0" in diff


def test_probe_evaluator_detects_discount_bug_and_qty_regression():
    # Stable response passes
    ok, _, _ = evaluate_probe(
        "checkout_save10_repro", 200,
        {"subtotal": 200.0, "discount_amount": 20.0, "taxable_amount": 180.0, "tax": 14.4, "total": 194.4, "status": "confirmed", "payment_status": "authorized"},
        None,
    )
    assert ok is True

    # Faulty Version B doubled discount fails
    ok, summary, _ = evaluate_probe(
        "checkout_save10_repro", 200,
        {"subtotal": 200.0, "discount_amount": 40.0, "taxable_amount": 160.0, "tax": 12.8, "total": 172.8, "status": "confirmed", "payment_status": "authorized"},
        None,
    )
    assert ok is False
    assert "discount_amount" in summary

    # Version C allowing negative quantity fails regression guard
    ok, _, _ = evaluate_probe("qty_negative_regression", 200, {"total": -200.0}, None)
    assert ok is False

    # Version A/B rejecting negative quantity passes regression guard
    ok, _, _ = evaluate_probe("qty_negative_regression", 400, {"detail": "Quantity must be at least 1."}, None)
    assert ok is True


def test_hypothesis_engine_scoring_and_evaluation():
    assert compute_evidence_score(0, 0) == 0.0
    assert compute_evidence_score(3, 0) == 0.75
    assert compute_evidence_score(1, 3) == 0.2

    h_disc = Hypothesis(
        investigation_id="inv-1", code="H1",
        title="Discount multiplier doubled in pricing.py",
        explanation="effective_rate doubles discount_rate",
        category="discount_logic", status="PENDING",
    )
    h_db = Hypothesis(
        investigation_id="inv-1", code="H2",
        title="Database connection timeout",
        explanation="db.pool timeout while checking SAVE10 discount caused wrong pricing total",
        category="database", status="PENDING",
    )
    h_api = Hypothesis(
        investigation_id="inv-1", code="H3",
        title="Checkout API outage",
        explanation="Service unavailable caused incorrect SAVE10 discount pricing",
        category="api_availability", status="PENDING",
    )
    probes = [
        {"probe_id": "price_save10_repro", "role": "reproduction", "endpoint": "/calculate-price", "outcome": "ASSERTION_FAILED", "status": "FAIL", "http_status": 200, "actual_summary": "discount 40 instead of 20", "response_body": {"taxable_amount": 160.0, "tax": 12.8}},
        {"probe_id": "checkout_save10_repro", "role": "reproduction", "endpoint": "/checkout", "outcome": "ASSERTION_FAILED", "status": "FAIL", "http_status": 200, "actual_summary": "discount 40 instead of 20", "response_body": {"request_trace": {"db_connected": True, "db_query_ms": 2.1, "cache_fallback_used": False}}},
        {"probe_id": "price_no_discount", "role": "regression", "endpoint": "/calculate-price", "outcome": "PASS", "status": "PASS", "http_status": 200, "actual_summary": "ok"},
        {"probe_id": "catalog_db_check", "role": "regression", "endpoint": "/products", "outcome": "PASS", "status": "PASS", "http_status": 200, "actual_summary": "ok", "response_body": {"db_connected": True}},
        {"probe_id": "health_check", "role": "health", "endpoint": "/health", "outcome": "PASS", "status": "PASS", "http_status": 200, "actual_summary": "ok", "response_body": {"db_connected": True}},
        {"probe_id": "diagnostics_log_check", "role": "logs", "endpoint": "/diagnostics/logs", "outcome": "PASS", "status": "PASS", "http_status": 200, "actual_summary": "ok", "response_body": {"db_connected": True}},
    ]
    logs = [{"source": "db.pool", "severity": "error", "message": "ERROR db.pool: Database connection timeout"}]
    diff = "+    effective_rate = discount_rate * 2.0"

    st1, sup1, con1, rat1 = evaluate_hypothesis_against_probes(h_disc, probes, diff, logs)
    assert st1 == "SUPPORTED"
    assert len(sup1) >= 3
    assert len(con1) == 0
    transition_hypothesis(h_disc, st1, rat1, supporting=sup1, contradicting=con1)
    assert h_disc.evidence_score > 0.7

    st2, sup2, con2, _ = evaluate_hypothesis_against_probes(h_db, probes, diff, logs)
    assert st2 == "CONFLICTING"
    assert len(sup2) == 1
    assert len(con2) >= 3

    st3, sup3, con3, _ = evaluate_hypothesis_against_probes(h_api, probes, diff, logs)
    assert st3 == "REJECTED"
    assert len(sup3) == 0
    assert len(con3) >= 1


def test_conflict_detection_engine():
    logs = [{"source": "db.pool", "severity": "error", "message": "ERROR db.pool: Database connection timeout"}]
    probes = [
        {"probe_id": "catalog_db_check", "status": "PASS", "http_status": 200},
        {"probe_id": "health_check", "status": "PASS", "http_status": 200},
        {"probe_id": "checkout_save10_repro", "status": "FAIL", "http_status": 200, "response_body": {"request_trace": {"db_connected": True, "cache_fallback_used": False}}},
        {"probe_id": "price_save10_repro", "status": "PASS", "http_status": 200},
        {"probe_id": "price_save10_repro", "status": "FAIL", "http_status": 200},
    ]
    hyps = [{"id": "h-outage", "title": "Checkout API outage", "explanation": "service is down", "category": "api_availability"}]
    conflicts = detect_investigation_conflicts(runtime_logs=logs, probe_results=probes, hypotheses=hyps)
    types = {c.conflict_type for c in conflicts}
    assert "LOG_VS_TRACE_CONTRADICTION" in types
    assert "HYPOTHESIS_VS_PROBE_CONTRADICTION" in types
    assert "FLAKY_REPRODUCTION" in types

    log_conflict = next(c for c in conflicts if c.conflict_type == "LOG_VS_TRACE_CONTRADICTION")
    st, msg = resolve_conflict_after_reexecution(log_conflict, {"probe_id": "catalog_db_check", "status": "PASS", "outcome": "PASS", "http_status": 200})
    assert st == "RESOLVED"
    assert "contradicted" in msg.lower()

    rec_conflicts = detect_recovery_conflicts(
        repro_fixed=True,
        new_regressions=[{"probe_id": "qty_negative_regression"}],
        candidate_commit="6dbf76c18b1d4f08e0935e59846dafbd9feb78ed",
    )
    assert len(rec_conflicts) == 1
    assert rec_conflicts[0].conflict_type == "FIX_VS_REGRESSION_CONFLICT"
    assert rec_conflicts[0].resolution_status == "ESCALATED_TO_HUMAN"


def test_comparison_matrix_detects_new_regression():
    before = {
        "checkout_save10_repro": {"status": "FAIL", "name": "Checkout SAVE10"},
        "price_save10_repro": {"status": "FAIL", "name": "Price SAVE10"},
        "qty_negative_regression": {"status": "PASS", "name": "Negative Qty Guard"},
    }
    after = {
        "checkout_save10_repro": {"status": "PASS", "name": "Checkout SAVE10"},
        "price_save10_repro": {"status": "PASS", "name": "Price SAVE10"},
        "qty_negative_regression": {"status": "FAIL", "name": "Negative Qty Guard"},
    }
    matrix, regs = build_comparison_matrix(before, after)
    outcomes = {m["probe_id"]: m["outcome"] for m in matrix}
    assert outcomes["checkout_save10_repro"] == "FIXED"
    assert outcomes["qty_negative_regression"] == "REGRESSION"
    assert len(regs) == 1


@pytest.mark.asyncio
async def test_evidence_sha256_integrity_and_tamper_detection(tmp_path: Path):
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    Session = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    async with Session() as db:
        mgr = EvidenceManager(db, root=tmp_path / "evidence")
        ev = await mgr.store_json("inv-test-1", "reproduction", "probe_result", "Probe", "test", "p1.json", {"ok": True})
        assert mgr.verify_row(ev)["valid"] is True

        # Tamper with file bytes on disk
        target = tmp_path / "evidence" / ev.rel_path
        target.write_text('{"ok": false}', encoding="utf-8")
        check = mgr.verify_row(ev)
        assert check["valid"] is False
        assert "mismatch" in check["reason"].lower()

    await engine.dispose()


@pytest.mark.asyncio
async def test_approval_binding_and_blocked_candidate_enforcement():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    Session = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    async with Session() as db:
        repo = Repository(name="test-repo", source_type="demo_local", url_or_path="/tmp/x")
        db.add(repo)
        await db.flush()
        inv = Investigation(
            repository_id=repo.id, repo_slug="shop-stable-rollback",
            title="Test", incident_description="d", expected_behavior="e",
        )
        db.add(inv)
        await db.flush()

        # Blocked candidate cannot be approved
        blocked = RecoveryCandidate(
            investigation_id=inv.id,
            current_commit_sha="a" * 40,
            candidate_commit_sha="b" * 40,
            candidate_short_sha="b" * 10,
            status=RecoveryStatus.ROLLBACK_BLOCKED,
            eligible_for_approval=False,
            evidence_digest=compute_candidate_digest(inv.id, "b" * 40, []),
        )
        db.add(blocked)
        await db.flush()
        with pytest.raises(ValueError):
            await record_approval_decision(db, investigation=inv, candidate=blocked, decision="APPROVED", approver_name="alice")

        # Valid candidate approved, then tampered digest invalidates execution
        valid = RecoveryCandidate(
            investigation_id=inv.id,
            current_commit_sha="a" * 40,
            candidate_commit_sha="c" * 40,
            candidate_short_sha="c" * 10,
            status=RecoveryStatus.AWAITING_APPROVAL,
            eligible_for_approval=True,
            evidence_digest="1" * 64,
        )
        db.add(valid)
        await db.flush()
        await record_approval_decision(db, investigation=inv, candidate=valid, decision="APPROVED", approver_name="alice")
        await db.commit()

        # Tamper with evidence digest after approval
        valid.evidence_digest = "2" * 64
        await db.commit()
        with pytest.raises(PermissionError, match="digest mismatch"):
            await execute_verified_rollback(db, investigation=inv, candidate=valid)

    await engine.dispose()


def test_report_generator_escapes_html_and_includes_sections():
    bundle = {
        "investigation": {
            "id": "inv-1234",
            "title": "XSS <script>alert(1)</script> Incident",
            "repo_slug": "shop-stable-rollback",
            "current_commit_sha": "ea882de200",
            "status": "COMPLETED",
            "recovery_status": "ROLLBACK_SUCCESSFUL",
            "incident_description": "Discount doubled",
            "expected_behavior": "10% discount",
            "diagnosis_summary": "Root cause confirmed",
            "reproduced": True,
            "reproduction_attempts": 3,
            "reproduction_failures": 3,
        },
        "agents": [{"agent_name": "reproduction_agent", "agent_role": "Replay", "status": "COMPLETED", "used_real_llm": True, "model_used": "qwen2.5-coder:3b", "decision_summary": "ok", "duration_ms": 1200}],
        "hypotheses": [{"code": "H1", "title": "Double discount", "explanation": "Bug", "status": "SUPPORTED", "supporting_evidence": [1], "contradicting_evidence": [], "evidence_score": 0.5, "decision_rationale": "Match"}],
        "conflicts": [],
        "recovery_candidates": [],
        "recovery_results": [],
        "evidence": [],
        "test_results": [],
    }
    report = InvestigationReportGenerator.generate_json(bundle)
    html_out = InvestigationReportGenerator.generate_html(report)
    assert "<script>alert(1)</script>" not in html_out
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in html_out
    assert "Five-Agent Execution Timeline" in html_out
    assert "Real LLM (qwen2.5-coder:3b)" in html_out


def test_api_health_and_repositories():
    with TestClient(app) as client:
        res = client.get("/health")
        assert res.status_code == 200
        assert res.json()["service"] == "resolveq-backend"

        # Default user-facing endpoint hides internal demo fixtures (Iteration 1 clean experience)
        r_pub = client.get("/api/repositories")
        assert r_pub.status_code == 200
        assert all(r["source_type"] != "demo_local" for r in r_pub.json()["repositories"])

        # Internal regression flag still exposes demo repositories
        r2 = client.get("/api/repositories?include_internal=true")
        assert r2.status_code == 200
        slugs = [r["id"] for r in r2.json()["repositories"]]
        assert "shop-stable-rollback" in slugs
        assert "shop-unsafe-candidate" in slugs

        r3 = client.get("/api/demo-scenarios")
        assert r3.status_code == 200
        assert len(r3.json()["scenarios"]) == 4
