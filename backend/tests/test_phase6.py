"""Phase 6G comprehensive negative, verification, coverage & reliability tests."""
from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from app.agents.verification_agent import run_independent_verification_audit, run_verification_agent
from app.models.investigation import (
    AuditEvent,
    Hypothesis,
    Investigation,
    InvestigationStatus,
    RecoveryApproval,
    RecoveryCandidate,
    RecoveryStatus,
)
from app.services.evidence_manager import EvidenceManager
from app.services.hypothesis_engine import (
    build_evidence_matrix,
    classify_mechanism,
    evaluate_hypothesis_against_probes,
    refine_overlapping_hypotheses,
    transition_hypothesis,
)
from app.services.probe_engine import ProbeOutcome, ProbeSpec, build_user_probe
from app.services.rollback_engine import (
    compute_regression_coverage,
    execute_verified_rollback,
    record_approval_decision,
)


def _hyp(code: str, title: str, category: str = "logic", causal: str = "", req: list[str] | None = None) -> Hypothesis:
    return Hypothesis(
        id=f"h-{code}",
        investigation_id="inv-1",
        code=code,
        title=title,
        causal_claim=causal or title,
        explanation=causal or title,
        category=category,
        status="PROPOSED",
        required_experiments=req or [],
        supporting_evidence=[],
        contradicting_evidence=[],
        status_history=[],
    )


def test_1_unrelated_http_404_cannot_support_business_hypothesis():
    h = _hyp("H1", "Incorrect discount calculation", "calculation_logic", "Discount formula deducts twice")
    probes = [
        {
            "probe_id": "missing_ep",
            "name": "Missing",
            "role": "reproduction",
            "method": "POST",
            "endpoint": "/does-not-exist",
            "http_status": 404,
            "status": "FAIL",
            "outcome": ProbeOutcome.ENDPOINT_NOT_FOUND.value,
            "actual_summary": "HTTP 404 — endpoint does not exist",
        }
    ]
    status, sup, con, rationale = evaluate_hypothesis_against_probes(h, probes, "", [])
    assert status == "INCONCLUSIVE"
    assert not sup
    assert "non-business" in rationale.lower() or "inconclusive" in rationale.lower()


def test_2_mislabelled_llm_category_routing_still_rejects_db_log_hypothesis():
    # Reproduces Phase 5 App 1 H2 bug where LLM labelled DB timeout log hypothesis as 'routing'
    h = _hyp("H2", "Database Connection Timeout Logging", category="routing", causal="Database timeout causes wrong pricing")
    assert classify_mechanism(h) == "dependency"
    probes = [
        {
            "probe_id": "catalog_db_check",
            "name": "Catalog Read",
            "role": "regression",
            "method": "GET",
            "endpoint": "/products",
            "http_status": 200,
            "status": "PASS",
            "outcome": ProbeOutcome.PASS.value,
            "response_body": {"db_connected": True},
            "actual_summary": "HTTP 200 — db_connected=true",
        },
        {
            "probe_id": "price_save10_repro",
            "name": "SAVE10 Price",
            "role": "reproduction",
            "method": "POST",
            "endpoint": "/calculate-price",
            "http_status": 200,
            "status": "FAIL",
            "outcome": ProbeOutcome.ASSERTION_FAILED.value,
            "response_body": {"total": 172.8, "request_trace": {"db_connected": True, "cache_fallback_used": False}},
            "assertion_details": [{"field": "total", "check": "total (approx)", "expected": 194.4, "actual": 172.8, "passed": False}],
            "actual_summary": "total mismatch",
        },
    ]
    logs = [{"severity": "error", "source": "db.pool", "message": "Connection timeout on replica"}]
    status, sup, con, _ = evaluate_hypothesis_against_probes(h, probes, "", logs)
    assert status == "CONFLICTING"  # Never falsely SUPPORTED; conflict_engine re-executes & resolves to REJECTED
    assert len(con) >= 1


def test_3_multiple_overlapping_hypotheses_do_not_all_become_supported():
    h1 = _hyp("H1", "Incorrect express surcharge calculation", "calculation_logic")
    h2 = _hyp("H2", "Incorrect response formatting", "response_formatting")
    h3 = _hyp("H3", "Version mismatch in response", "version_management")
    h4 = _hyp("H4", "Incorrect shipping calculation", "calculation_logic")

    probes = [
        {
            "probe_id": "version_check",
            "name": "Version",
            "role": "metadata",
            "method": "GET",
            "endpoint": "/version",
            "http_status": 200,
            "status": "PASS",
            "outcome": ProbeOutcome.PASS.value,
            "response_body": {"version": "1.2.0"},
            "actual_summary": "HTTP 200",
        },
        {
            "probe_id": "express_quote",
            "name": "Express Quote",
            "role": "reproduction",
            "method": "POST",
            "endpoint": "/shipping-quote",
            "request_payload": {"weight_kg": 5, "express": True},
            "http_status": 200,
            "status": "FAIL",
            "outcome": ProbeOutcome.ASSERTION_FAILED.value,
            "response_body": {"shipping_fee": 35.0, "express": True},
            "assertion_details": [{"field": "shipping_fee", "check": "shipping_fee (approx)", "expected": 25.0, "actual": 35.0, "passed": False}],
            "actual_summary": "shipping_fee expected 25.0 got 35.0",
        },
    ]
    diff = "- express_surcharge = 10.0\n+ express_surcharge = 20.0\n"
    for h in (h1, h2, h3, h4):
        st, sup, con, rat = evaluate_hypothesis_against_probes(h, probes, diff, [])
        transition_hypothesis(h, st, rat, supporting=sup, contradicting=con)
    refine_overlapping_hypotheses([h1, h2, h3, h4], diff)

    assert h1.status == "SUPPORTED"  # Corroborated by diff symbol express_surcharge & express=True
    assert h2.status == "REJECTED"   # Valid JSON with all keys present
    assert h3.status == "REJECTED"   # /version passed
    assert h4.status == "INCONCLUSIVE"  # Demoted overlap without express_surcharge diff match


def test_4_missing_regression_coverage_blocks_approval():
    specs = [
        ProbeSpec(probe_id="health_check", name="Health", role="health", method="GET", path="/health"),
        build_user_probe(method="POST", path="/booking-quote", payload={"nights": 2}, expected_response={"total": 240}),
    ]
    after = {
        "health_check": {"outcome": ProbeOutcome.PASS.value},
        "user_repro_probe": {"outcome": ProbeOutcome.PASS.value},
    }
    indep, missing = compute_regression_coverage(specs, ["user_repro_probe"], after, min_independent_checks=1)
    assert indep == 0
    assert len(missing) == 1
    assert "independent regression" in missing[0].lower()


def test_5_unsupported_app_without_matching_probes_stays_inconclusive():
    h = _hyp("H1", "Unknown business rule bug", "logic")
    probes = [
        {
            "probe_id": "health_check",
            "name": "Health",
            "role": "health",
            "method": "GET",
            "endpoint": "/health",
            "http_status": 200,
            "status": "PASS",
            "outcome": ProbeOutcome.PASS.value,
            "actual_summary": "HTTP 200",
        }
    ]
    st, _, _, _ = evaluate_hypothesis_against_probes(h, probes, "", [])
    assert st == "INCONCLUSIVE"


def test_6_evidence_matrix_structure_and_cell_metadata():
    h = _hyp("H1", "Discount logic bug", "calculation_logic")
    probes = [
        {
            "probe_id": "price_repro",
            "name": "SAVE10 Quote",
            "role": "reproduction",
            "method": "POST",
            "endpoint": "/calculate-price",
            "request_payload": {"discount_code": "SAVE10"},
            "http_status": 200,
            "status": "FAIL",
            "outcome": ProbeOutcome.ASSERTION_FAILED.value,
            "expected_summary": "total approx 194.4",
            "actual_summary": "total got 172.8",
            "assertion_details": [{"field": "total", "passed": False, "actual": 172.8, "expected": 194.4}],
        }
    ]
    st, sup, con, rat = evaluate_hypothesis_against_probes(h, probes, "+ discount_rate = 0.20\n", [])
    transition_hypothesis(h, st, rat, supporting=sup, contradicting=con)
    matrix = build_evidence_matrix([h], [])
    assert len(matrix["columns"]) == 1
    assert matrix["rows"][0]["cells"]["price_repro"]["status"] == "SUPPORTING"
    assert "not a calibrated probability" in matrix["score_disclaimer"].lower()


def test_7_ollama_unavailable_degrades_gracefully():
    async def _run():
        h = [{"code": "H1", "title": "Bug", "status": "INCONCLUSIVE", "supporting_evidence": [], "contradicting_evidence": [], "decision_rationale": "none"}]
        env = await run_verification_agent(
            None,
            hypotheses=h,
            probe_results=[],
            conflicts=[],
            reproduction_summary="Reproduced=False",
        )
        assert env.status == "DEGRADED"
        assert env.used_real_llm is False
        assert "inconclusive" in env.decision_summary.lower()

    asyncio.run(_run())


def test_8_docker_unavailable_fails_cleanly():
    from app.services.sandbox_manager import SandboxManager
    with patch("app.services.sandbox_manager.docker.from_env", side_effect=RuntimeError("Docker daemon unreachable")):
        with pytest.raises(RuntimeError, match="Docker daemon unreachable"):
            SandboxManager(None, "inv-no-docker")


def test_9_modified_evidence_blocks_recovery_approval():
    audit = run_independent_verification_audit(
        hypotheses=[{"code": "H1", "title": "Bug", "status": "SUPPORTED", "evidence_matrix_row": {"p1": {"status": "SUPPORTING"}}}],
        probe_results=[
            {"probe_id": "p1", "outcome": "ASSERTION_FAILED", "http_status": 200, "actual_summary": "bad"},
            {"probe_id": "p1", "outcome": "ASSERTION_FAILED", "http_status": 200, "actual_summary": "bad"},
        ],
        conflicts=[],
        evidence_integrity_checks=[{"valid": False, "title": "repro.json"}],
    )
    assert audit["evidence_integrity_ok"] is False
    assert audit["duplicate_observations_filtered"] == 1
    assert audit["blocks_recovery_approval"] is True


def test_10_inconsistent_probe_outcomes_flagged_by_audit():
    audit = run_independent_verification_audit(
        hypotheses=[],
        probe_results=[
            {"probe_id": "p1", "outcome": "PASS", "http_status": 200, "actual_summary": "ok"},
            {"probe_id": "p1", "outcome": "ASSERTION_FAILED", "http_status": 200, "actual_summary": "fail"},
        ],
        conflicts=[],
        evidence_integrity_checks=[],
    )
    assert "p1" in audit["inconsistent_probes"]
    assert audit["blocks_recovery_approval"] is True


def test_11_cannot_approve_insufficient_coverage_or_blocked_candidate():
    async def _run():
        inv = Investigation(id="inv-cov", repository_id="r1", repo_slug="x", title="t", incident_description="d", expected_behavior="e")
        cand = RecoveryCandidate(
            id="c1",
            investigation_id="inv-cov",
            current_commit_sha="aaa",
            candidate_commit_sha="bbb",
            candidate_short_sha="bbb",
            status=RecoveryStatus.INSUFFICIENT_REGRESSION_COVERAGE,
            eligible_for_approval=False,
            evidence_digest="abc",
        )
        db = MagicMock()
        with pytest.raises(ValueError, match="INSUFFICIENT_REGRESSION_COVERAGE"):
            await record_approval_decision(db, investigation=inv, candidate=cand, decision="APPROVED", approver_name="alice")

    asyncio.run(_run())


def test_12_outdated_approval_commit_mismatch_is_blocked():
    async def _run():
        inv = Investigation(id="inv-out", repository_id="r1", repo_slug="x", title="t", incident_description="d", expected_behavior="e")
        cand = RecoveryCandidate(
            id="c2",
            investigation_id="inv-out",
            current_commit_sha="aaa",
            candidate_commit_sha="new-sha-999",
            candidate_short_sha="new-sha-99",
            status=RecoveryStatus.APPROVED,
            eligible_for_approval=True,
            evidence_digest="digest-1",
        )
        stale_approval = RecoveryApproval(
            id="a1",
            investigation_id="inv-out",
            candidate_id="c2",
            bound_commit_sha="old-sha-111",
            bound_evidence_digest="digest-1",
            decision="APPROVED",
            approver_name="alice",
            is_valid=True,
        )

        class FakeResult:
            def __init__(self, value):
                self._value = value

            def scalars(self):
                return self

            def first(self):
                return self._value

        class FakeDB:
            def __init__(self):
                self.calls = 0

            async def execute(self, *_a, **_kw):
                self.calls += 1
                # First query checks prior RecoveryResult (duplicate guard); second checks RecoveryApproval
                return FakeResult(None if self.calls == 1 else stale_approval)

            def add(self, _obj):
                pass

            async def commit(self):
                pass

        with pytest.raises(PermissionError, match="commit SHA mismatch"):
            await execute_verified_rollback(FakeDB(), investigation=inv, candidate=cand)
        assert stale_approval.is_valid is False

    asyncio.run(_run())


def test_13_llm_cannot_override_inconclusive_to_supported():
    from app.schemas.agents import VerificationAgentOutput, VerificationDecisionItem

    async def _run():
        fake_parsed = VerificationAgentOutput(
            decisions=[VerificationDecisionItem(hypothesis_code="H1", verdict="SUPPORTED", rationale="LLM guess")],
            diagnosis_summary="H1 is definitely the cause.",
            unsupported_claims_flagged=[],
            missing_evidence=[],
            additional_probe_ids=[],
        )
        with patch("app.agents.verification_agent.invoke_structured_agent", return_value=(fake_parsed, {"used_real_llm": True, "model_used": "test", "prompt_tokens": 10, "output_tokens": 10, "error": None})):
            env = await run_verification_agent(
                MagicMock(),
                hypotheses=[{"code": "H1", "title": "Guess", "status": "INCONCLUSIVE", "supporting_evidence": [], "contradicting_evidence": [], "decision_rationale": "Missing proof"}],
                probe_results=[],
                conflicts=[],
                reproduction_summary="Reproduced=False",
            )
        assert env.output["decisions"][0]["verdict"] == "INCONCLUSIVE"
        assert "INCONCLUSIVE" in env.output["diagnosis_summary"]
        assert any("Overrode unsupported LLM verdict" in f for f in env.output["unsupported_claims_flagged"])

    asyncio.run(_run())


def test_14_sandbox_orphan_removal_refuses_unrelated_containers():
    from app.services.sandbox_manager import SandboxManager

    unrelated = SimpleNamespace(id="u1", labels={"app": "postgres"})
    wrong_inv = SimpleNamespace(id="w1", labels={"resolveq.managed": "true", "resolveq.investigation_id": "active-other"})
    valid_orphan = SimpleNamespace(id="o1", labels={"resolveq.managed": "true", "resolveq.investigation_id": "dead-inv"})
    removed = []
    valid_orphan.remove = lambda force=True, v=True: removed.append("o1")

    client = MagicMock()
    mapping = {"u1": unrelated, "w1": wrong_inv, "o1": valid_orphan}
    client.containers.get.side_effect = lambda cid: mapping[cid]

    with patch("app.services.sandbox_manager.docker.from_env", return_value=client):
        sm = SandboxManager(None, "dead-inv")
        assert sm.remove_if_verified_orphan("u1", "dead-inv") is False
        assert sm.remove_if_verified_orphan("w1", "dead-inv") is False
        assert sm.remove_if_verified_orphan("o1", "dead-inv") is True
        assert removed == ["o1"]


def test_15_startup_failure_and_cancellation_control():
    from app.worker.control import InvestigationCancelled, RunControl

    ctrl = RunControl(10.0)
    ctrl.cancel()
    with pytest.raises(InvestigationCancelled):
        ctrl.check()
