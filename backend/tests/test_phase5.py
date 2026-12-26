"""Phase 5 regression & negative tests for ResolveQ's application-independent engine."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.models.investigation import Hypothesis
from app.services.conflict_engine import detect_investigation_conflicts
from app.services.hypothesis_engine import evaluate_hypothesis_against_probes
from app.services.probe_engine import (
    AssertionSpec,
    ProbeOutcome,
    ProbeSpec,
    build_user_probe,
    evaluate_probe_spec,
    generic_health_probe,
    load_profiles,
    select_profile,
)
from app.services.repo_registry import RepoRegistrationError, validate_approved_local_path


def test_unexpected_404_is_endpoint_not_found_and_never_supports_business_diagnosis():
    spec = build_user_probe(
        method="POST",
        path="/calculate-price",
        payload={"product_id": "X", "quantity": 1},
        expected_status=200,
        expected_response={"total": 100.0},
    )
    outcome, summary, _ = evaluate_probe_spec(spec, 404, {"detail": "Not Found"}, None)
    assert outcome == ProbeOutcome.ENDPOINT_NOT_FOUND.value
    assert "does not exist" in summary.lower()

    # Hypothesis MUST become INCONCLUSIVE, never SUPPORTED!
    h = Hypothesis(
        investigation_id="neg-404",
        code="H1",
        title="Pricing calculation bug",
        explanation="Calculation returns wrong amount",
        category="calculation_logic",
        status="PENDING",
        required_experiments=[spec.probe_id],
    )
    probes = [{
        "probe_id": spec.probe_id,
        "role": "reproduction",
        "endpoint": "/calculate-price",
        "http_status": 404,
        "status": "FAIL",
        "outcome": ProbeOutcome.ENDPOINT_NOT_FOUND.value,
        "actual_summary": summary,
        "response_body": {"detail": "Not Found"},
    }]
    st, sup, con, rationale = evaluate_hypothesis_against_probes(h, probes, "+ x = 1", [])
    assert st == "INCONCLUSIVE"
    assert sup == []
    assert "inconclusive" in rationale.lower()


def test_expected_404_validation_probe_passes():
    spec = ProbeSpec(
        probe_id="unknown_item",
        name="Unknown Item",
        role="regression",
        method="GET",
        path="/items/999",
        expected_status=[404],
        assertions=[],
    )
    outcome, _, _ = evaluate_probe_spec(spec, 404, {"detail": "Not found"}, None)
    assert outcome == ProbeOutcome.PASS.value


def test_generic_health_check_requires_no_database_field():
    hp = generic_health_probe("/health")
    outcome, _, _ = evaluate_probe_spec(hp, 200, {"status": "ok"}, None)
    assert outcome == ProbeOutcome.PASS.value


def test_declarative_probe_blocks_traversal_and_external_urls():
    with pytest.raises(Exception):
        ProbeSpec(probe_id="bad1", name="Bad", method="GET", path="/../etc/passwd")
    with pytest.raises(Exception):
        ProbeSpec(probe_id="bad2", name="Bad", method="GET", path="http://example.com/hook")


def test_timeout_and_connection_error_classification():
    spec = generic_health_probe("/health")
    out_t, _, _ = evaluate_probe_spec(spec, None, None, "timed out", "timeout")
    assert out_t == ProbeOutcome.TIMEOUT.value
    out_c, _, _ = evaluate_probe_spec(spec, None, None, "refused", "connection_error")
    assert out_c == ProbeOutcome.CONNECTION_ERROR.value


def test_declarative_profiles_load_and_match_by_openapi_paths():
    profiles = load_profiles()
    ids = {p.profile_id for p in profiles}
    assert "storefront_ecommerce" in ids
    assert "shipping_fee_service" in ids

    matched = select_profile(discovered_paths=["/shipping-quote", "/health", "/version"])
    assert matched is not None and matched.profile_id == "shipping_fee_service"

    none_matched = select_profile(discovered_paths=["/bookings/quote", "/health"])
    assert none_matched is None


def test_generic_conflict_engine_health_vs_functional_failure():
    probes = [
        {"probe_id": "health_check", "role": "health", "outcome": "PASS", "status": "PASS", "http_status": 200, "endpoint": "/health"},
        {"probe_id": "booking_repro", "role": "reproduction", "outcome": "ASSERTION_FAILED", "status": "FAIL", "http_status": 200, "endpoint": "/bookings/quote"},
    ]
    conflicts = detect_investigation_conflicts(runtime_logs=[], probe_results=probes, hypotheses=[])
    assert any(c.conflict_type == "HEALTH_VS_FUNCTIONAL_FAILURE" for c in conflicts)


def test_repo_registration_rejects_testq_and_outside_paths():
    from app.config import APP_ROOT
    testq_dir = APP_ROOT.parent / "TestQ"
    with pytest.raises(RepoRegistrationError):
        validate_approved_local_path(str(testq_dir))
    with pytest.raises(RepoRegistrationError):
        validate_approved_local_path(r"C:\Windows\System32")
