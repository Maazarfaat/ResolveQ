"""Iteration 2 regression tests: evidence accuracy, visual recovery, defect grouping, AI grounding, timing."""
from __future__ import annotations

import hashlib
from pathlib import Path

from app.services.browser_service import _build_unique_artifact_name
from app.services.report_generator import InvestigationReportGenerator
from app.services.report_insights import (
    build_api_visual_comparisons,
    build_source_code_evidence,
    ground_ai_explanations,
    group_findings_into_defects,
    resolve_screenshot_provenance,
    separate_investigation_and_recovery_metrics,
)
from app.services.requirement_engine import evaluate_requirements_from_tests

_PNG_A = bytes.fromhex(
    "89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c489"
    "0000000a49444154789c63000100000500010d0a2db40000000049454e44ae426082"
)
_PNG_B = bytes.fromhex(
    "89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c489"
    "0000000d49444154789c63f8cfc0f01f00050001ff89993d1d0000000049454e44ae426082"
)
_PNG_C = bytes.fromhex(
    "89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c489"
    "0000000d49444154789c6360f8cf000000040100015b7b6e350000000049454e44ae426082"
)


def _sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def _write(root: Path, rel: str, data: bytes) -> None:
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data)


def test_unique_artifact_names_prevent_cross_revision_overwrites():
    n_init = _build_unique_artifact_name(
        phase="functional_tests", test_id="NAV-002", filename="screenshot_NAV-002.png",
        execution_id="exec01", commit_sha="47870d878174",
    )
    n_cand1 = _build_unique_artifact_name(
        phase="candidate_verification", test_id="NAV-002", filename="screenshot_NAV-002.png",
        execution_id="exec02", commit_sha="2d9b59a17f00", candidate_id="cand-1111",
    )
    n_post = _build_unique_artifact_name(
        phase="post_recovery", test_id="NAV-002", filename="screenshot_NAV-002.png",
        execution_id="exec03", commit_sha="8ee001444a00", candidate_id="cand-2222",
    )
    assert len({n_init, n_cand1, n_post}) == 3
    assert "47870d87" in n_init
    assert "cand-111" in n_cand1
    assert "post_recovery" in n_post


def test_legacy_discovery_404_and_ambiguous_functional_capture_honestly_classified(tmp_path: Path):
    inv_id = "inv-legacy-bl"
    _write(tmp_path, f"{inv_id}/browser_discovery/homepage.png", _PNG_A)
    _write(tmp_path, f"{inv_id}/browser_discovery/page-002.png", _PNG_B)
    _write(tmp_path, f"{inv_id}/functional_tests/NAV-002_screenshot_NAV-002.png", _PNG_C)

    report = {
        "meta": {"version": "1.2.0", "generated_at": "2027-01-01T12:00:00Z"},
        "investigation": {
            "id": inv_id,
            "title": "Broken Link Legacy",
            "repo_slug": "broken-link-recovery-fixture",
            "mode": "repo_analysis",
            "status": "COMPLETED",
            "recovery_status": "ROLLBACK_SUCCESSFUL",
            "current_commit_sha": "47870d87817480cd9c9a20613de9e685b0101026",
            "browser_map": {
                "pages": [
                    {"url": "http://127.0.0.1:8080/", "status": 200, "navigation": "ok"},
                    {"url": "http://127.0.0.1:8080/contact.html", "status": 404, "navigation": "http_error"},
                ]
            },
        },
        "agents": [],
        "hypotheses": [],
        "conflicts": [],
        "test_results": [
            {"probe_id": "NAV-002", "phase": "functional_test", "name": "Internal route /contact.html", "status": "FAIL", "outcome": "ASSERTION_FAILED", "endpoint": "/contact.html", "http_method": "UI"},
            {"probe_id": "NAV-002", "phase": "post_recovery", "name": "Internal route /contact.html", "status": "PASS", "outcome": "PASS", "endpoint": "/contact.html", "http_method": "UI"},
        ],
        "findings": [
            {"title": "Browser navigation error on http://127.0.0.1:8080/contact.html", "verification_status": "CONFIRMED", "category": "APPLICATION_DEFECT", "source": "browser_discovery", "affected_target": "http://127.0.0.1:8080/contact.html", "observed_behavior": "Observed HTTP 404"},
            {"title": "Failed test: Internal route /contact.html renders without HTTP error", "verification_status": "CONFIRMED", "category": "APPLICATION_DEFECT", "source": "browser_functional_test", "affected_target": "/contact.html", "observed_behavior": "Navigation returned HTTP 404"},
        ],
        "recovery_candidates": [{"id": "c1", "candidate_commit_sha": "8ee001444a", "candidate_short_sha": "8ee001444a", "status": "ROLLBACK_SUCCESSFUL", "repro_fixed": True, "regression_passed": 4, "regression_total": 4, "comparison_matrix": []}],
        "recovery_approvals": [{"decision": "APPROVED", "approver_name": "tester", "bound_commit_sha": "8ee001444a"}],
        "recovery_results": [{"candidate_id": "c1", "status": "ROLLBACK_SUCCESSFUL", "previous_commit_sha": "47870d8781", "restored_commit_sha": "8ee001444a", "post_regression_passed": 4, "post_regression_total": 4, "post_health_ok": True, "post_repro_fixed": True, "summary": "Restored"}],
        "evidence": [
            {"id": "e1", "investigation_id": inv_id, "phase": "browser_discovery", "kind": "browser_screenshot", "title": "homepage.png", "rel_path": f"{inv_id}/browser_discovery/homepage.png", "media_type": "image/png", "size_bytes": len(_PNG_A), "sha256": _sha(_PNG_A), "metadata_json": {"page_url": "http://127.0.0.1:8080/"}, "integrity": {"valid": True}},
            {"id": "e2", "investigation_id": inv_id, "phase": "browser_discovery", "kind": "browser_screenshot", "title": "page-002.png", "rel_path": f"{inv_id}/browser_discovery/page-002.png", "media_type": "image/png", "size_bytes": len(_PNG_B), "sha256": _sha(_PNG_B), "metadata_json": {"page_url": "http://127.0.0.1:8080/contact.html"}, "integrity": {"valid": True}},
            {"id": "e3", "investigation_id": inv_id, "phase": "functional_tests", "kind": "test_screenshot", "title": "NAV-002: screenshot_NAV-002.png", "rel_path": f"{inv_id}/functional_tests/NAV-002_screenshot_NAV-002.png", "media_type": "image/png", "size_bytes": len(_PNG_C), "sha256": _sha(_PNG_C), "metadata_json": {}, "integrity": {"valid": True}},
        ],
    }

    html_out = InvestigationReportGenerator.generate_html(report, include_screenshots=True, evidence_root=tmp_path)
    # 1. Discovery 404 screenshot MUST be classified under Confirmed defects, NOT Passed homepage!
    assert "Discovery error page: /contact.html (HTTP 404)" in html_out
    assert "Application homepage overview" not in html_out
    # 2. Ambiguous legacy NAV-002 screenshot MUST NOT be falsely bound to failed NAV-002
    assert "Unclassified historical screenshots (1)" in html_out
    assert "cannot be reliably attributed" in html_out
    # 3. Two duplicate HTTP 404 findings grouped into 1 unique defect!
    assert "Unique Confirmed Application Defects (1)" in html_out
    assert "Supporting findings grouped into this defect (2)" in html_out


def test_modern_provenance_renders_before_candidate_after_side_by_side(tmp_path: Path):
    inv_id = "inv-modern-vis"
    _write(tmp_path, f"{inv_id}/functional_tests/fail.png", _PNG_A)
    _write(tmp_path, f"{inv_id}/candidate_verification/cand.png", _PNG_B)
    _write(tmp_path, f"{inv_id}/post_recovery/post.png", _PNG_C)

    report = {
        "meta": {"version": "1.2.0", "generated_at": "2027-01-01T12:00:00Z"},
        "investigation": {"id": inv_id, "title": "Modern Visual", "repo_slug": "app", "mode": "repo_analysis", "status": "COMPLETED", "recovery_status": "ROLLBACK_SUCCESSFUL", "current_commit_sha": "11111111"},
        "agents": [], "hypotheses": [], "conflicts": [], "findings": [],
        "test_results": [
            {"probe_id": "NAV-002", "phase": "functional_test", "status": "FAIL", "outcome": "ASSERTION_FAILED", "endpoint": "/contact.html", "http_method": "UI"},
            {"probe_id": "NAV-002", "phase": "candidate_verification", "candidate_id": "c1", "status": "PASS", "outcome": "PASS", "endpoint": "/contact.html", "http_method": "UI", "commit_sha": "22222222"},
            {"probe_id": "NAV-002", "phase": "post_recovery", "candidate_id": "c1", "status": "PASS", "outcome": "PASS", "endpoint": "/contact.html", "http_method": "UI", "commit_sha": "22222222"},
        ],
        "recovery_candidates": [{"id": "c1", "candidate_commit_sha": "22222222", "candidate_short_sha": "22222222", "status": "ROLLBACK_SUCCESSFUL", "repro_fixed": True, "regression_passed": 4, "regression_total": 4, "comparison_matrix": []}],
        "recovery_approvals": [],
        "recovery_results": [{"candidate_id": "c1", "status": "ROLLBACK_SUCCESSFUL", "previous_commit_sha": "11111111", "restored_commit_sha": "22222222", "post_regression_passed": 4, "post_regression_total": 4, "post_health_ok": True, "post_repro_fixed": True}],
        "evidence": [
            {"id": "ev-b", "investigation_id": inv_id, "phase": "functional_tests", "kind": "test_screenshot", "title": "fail", "rel_path": f"{inv_id}/functional_tests/fail.png", "media_type": "image/png", "size_bytes": len(_PNG_A), "sha256": _sha(_PNG_A), "integrity": {"valid": True}, "metadata_json": {"execution_phase": "functional_tests", "test_id": "NAV-002", "test_result": "FAIL", "http_status": 404, "page_url": "/contact.html", "commit_sha": "11111111", "captured_at": "2027-01-01T10:00:00Z", "screenshot_type": "failure_end_of_test"}},
            {"id": "ev-c", "investigation_id": inv_id, "phase": "candidate_verification", "kind": "test_screenshot", "title": "cand", "rel_path": f"{inv_id}/candidate_verification/cand.png", "media_type": "image/png", "size_bytes": len(_PNG_B), "sha256": _sha(_PNG_B), "integrity": {"valid": True}, "metadata_json": {"execution_phase": "candidate_verification", "test_id": "NAV-002", "candidate_id": "c1", "test_result": "PASS", "http_status": 200, "page_url": "/contact.html", "commit_sha": "22222222", "captured_at": "2027-01-01T10:05:00Z", "screenshot_type": "candidate_preview"}},
            {"id": "ev-p", "investigation_id": inv_id, "phase": "post_recovery", "kind": "test_screenshot", "title": "post", "rel_path": f"{inv_id}/post_recovery/post.png", "media_type": "image/png", "size_bytes": len(_PNG_C), "sha256": _sha(_PNG_C), "integrity": {"valid": True}, "metadata_json": {"execution_phase": "post_recovery", "test_id": "NAV-002", "candidate_id": "c1", "test_result": "PASS", "http_status": 200, "page_url": "/contact.html", "commit_sha": "22222222", "captured_at": "2027-01-01T10:10:00Z", "screenshot_type": "post_recovery_verification"}},
        ],
    }
    html_out = InvestigationReportGenerator.generate_html(report, include_screenshots=True, evidence_root=tmp_path)
    assert "Visual Recovery Comparison (Genuine Stored Captures Only)" in html_out
    assert "Before Recovery" in html_out
    assert "Candidate Preview (Not Deployed)" in html_out
    assert "After Recovery" in html_out
    assert "Unclassified historical screenshots" not in html_out


def test_defect_grouping_merges_duplicates_but_keeps_unrelated_same_endpoint_separate():
    findings = [
        {"title": "Browser navigation error on http://127.0.0.1:8080/contact.html", "verification_status": "CONFIRMED", "category": "APPLICATION_DEFECT", "source": "browser_discovery", "affected_target": "http://127.0.0.1:8080/contact.html", "observed_behavior": "Observed HTTP 404"},
        {"title": "Failed test: Internal route /contact.html", "verification_status": "CONFIRMED", "category": "APPLICATION_DEFECT", "source": "browser_functional_test", "affected_target": "/contact.html", "observed_behavior": "Navigation returned HTTP 404"},
        {"title": "Server crash on /contact.html", "verification_status": "CONFIRMED", "category": "APPLICATION_DEFECT", "source": "browser_functional_test", "affected_target": "/contact.html", "observed_behavior": "Navigation returned HTTP 500"},
    ]
    res = group_findings_into_defects(findings, commit_sha="abc")
    assert res["unique_defect_count"] == 2
    assert res["supporting_finding_count"] == 3
    assert res["grouped_duplicates_collapsed"] == 1


def test_generic_api_visual_comparison_works_for_pricing_and_inventory():
    # Non-Inventory pricing discount example (proves zero hardcoding!)
    comps = build_api_visual_comparisons(
        test_results=[
            {
                "probe_id": "price_1", "phase": "reproduction", "name": "Calculate Discount Total",
                "http_method": "POST", "endpoint": "/checkout/price", "http_status": 200, "status": "FAIL",
                "request_payload": {"amount": 100, "coupon": "SAVE10"},
                "response_body": {"total": 80.0, "discount": 20.0},
                "assertion_details": [
                    {"field": "total", "op": "eq", "expected": 90.0, "actual": 80.0, "passed": False},
                    {"field": "discount", "op": "eq", "expected": 10.0, "actual": 20.0, "passed": False},
                ],
            },
            {
                "probe_id": "price_1", "phase": "post_recovery", "candidate_id": "c1", "name": "Calculate Discount Total",
                "http_method": "POST", "endpoint": "/checkout/price", "http_status": 200, "status": "PASS",
                "request_payload": {"amount": 100, "coupon": "SAVE10"},
                "response_body": {"total": 90.0, "discount": 10.0},
                "assertion_details": [],
            },
        ],
        candidates=[{"id": "c1", "status": "ROLLBACK_SUCCESSFUL", "eligible_for_approval": True}],
        recovery_results=[{"candidate_id": "c1", "status": "ROLLBACK_SUCCESSFUL"}],
    )
    assert len(comps) == 1
    assert comps[0]["is_business_logic_mismatch"] is True
    assert "double the expected value" in comps[0]["plain_explanation"]
    assert any(b["field"] == "discount" and b["restored"] == 10.0 for b in comps[0]["numeric_bars"])


def test_source_diff_orientation_and_ai_grounding_and_timing():
    diff = (
        "diff --git a/app.py b/app.py\n"
        "--- a/app.py\n"
        "+++ b/app.py\n"
        "@@ -10,1 +10,1 @@\n"
        "-deducted = req.quantity\n"
        "+deducted = req.quantity * 2\n"
    )
    se = build_source_code_evidence(
        inv={"current_commit_sha": "curr123456"},
        defect_groups=[{"root_cause_status": "SUPPORTED_ROOT_CAUSE", "affected_file": "app.py:10"}],
        candidates=[{"id": "c1", "candidate_short_sha": "prev654321", "candidate_tag": "v1.0.0", "status": "ROLLBACK_SUCCESSFUL", "eligible_for_approval": True, "diff_summary": diff}],
        recovery_results=[{"candidate_id": "c1", "status": "ROLLBACK_SUCCESSFUL"}],
    )
    assert se[0]["certainty"] == "Verified behavioural correction"
    rows = se[0]["files"][0]["rows"]
    assert any(r["kind"] == "restored" and "req.quantity" in r["cand_code"] for r in rows)
    assert any(r["kind"] == "removed" and "* 2" in r["curr_code"] for r in rows)

    # AI grounding catches both overstated 2048 prose AND "data corruption" prose
    g_2048 = ground_ai_explanations(
        inv={"diagnosis_summary": "INSUFFICIENT"},
        agents=[{"agent_name": "hypothesis_agent", "used_real_llm": True, "decision_summary": "The game is experiencing issues with movement."}],
        hypotheses=[{"code": "H1", "title": "Move", "status": "REJECTED"}],
        defect_groups=[], api_comparisons=[], req_cov={"total_requirements": 5, "verified_requirements": 3}, recovery_results=[],
    )
    assert g_2048["has_conflicts"] is True

    g_inv = ground_ai_explanations(
        inv={"diagnosis_summary": "The issue is likely related to inventory data corruption."},
        agents=[{"agent_name": "verification_agent", "used_real_llm": True, "decision_summary": "Confirmed inventory data corruption."}],
        hypotheses=[], defect_groups=[{"defect_id": "DEF-01"}],
        api_comparisons=[{"is_business_logic_mismatch": True, "numeric_bars": [{"field": "allocated_quantity"}]}],
        req_cov={}, recovery_results=[{"status": "ROLLBACK_SUCCESSFUL"}],
    )
    assert g_inv["diagnosis_overridden"] is True
    assert "No persistent database corruption" in g_inv["authoritative_diagnosis"]

    # Honest agent timing (0ms completed agent -> "Timing unavailable")
    report = {
        "meta": {"version": "1.2.0", "generated_at": "2027-01-01T12:00:00Z"},
        "investigation": {"id": "inv-t", "title": "Timing Test", "repo_slug": "app", "mode": "report_incident", "status": "COMPLETED", "recovery_status": "INSUFFICIENT_EVIDENCE"},
        "agents": [{"agent_name": "experiment_agent", "agent_role": "Exec", "status": "COMPLETED", "used_real_llm": False, "duration_ms": 0.0, "decision_summary": "Ran checks"}],
        "hypotheses": [], "conflicts": [], "test_results": [], "findings": [], "evidence": [],
    }
    html_out = InvestigationReportGenerator.generate_html(report)
    assert "Timing unavailable" in html_out
    assert "<span>0ms</span>" not in html_out


def test_compound_requirement_downgrades_unverified_subconditions():
    reqs = [
        {"id": "R1", "statement": "Arrow keys should move tiles in the corresponding direction.", "status": "NOT_EXECUTED", "linked_test_ids": ["T1"]},
        {"id": "R4", "statement": "Starting a new game should reset the score to zero and initialize two tiles.", "status": "NOT_EXECUTED", "linked_test_ids": ["T2"]},
    ]
    exec_res = [
        {"test_id": "T1", "result": {"status": "PASS", "assertions": [{"assertion": "assert_state_change", "actual": "changed"}]}},
        {"test_id": "T2", "result": {"status": "PASS", "assertions": [{"assertion": "assert_number", "actual": "0"}]}},
    ]
    out = evaluate_requirements_from_tests(reqs, exec_res)
    assert out[0]["status"] == "PARTIALLY_VERIFIED"
    assert "directional movement" in out[0]["reason"]
    assert out[1]["status"] == "PARTIALLY_VERIFIED"
    assert "initialized item count" in out[1]["reason"]


def test_separated_metrics_never_combine_denominators():
    res = separate_investigation_and_recovery_metrics(
        inv={"current_commit_sha": "aaa", "reproduced": True, "reproduction_attempts": 3, "reproduction_failures": 3},
        tests=[
            {"probe_id": "p1", "phase": "reproduction", "status": "FAIL"},
            {"probe_id": "p2", "phase": "reproduction", "status": "PASS"},
            {"probe_id": "p1", "phase": "post_recovery", "status": "PASS"},
        ],
        defect_summary={"unique_defect_count": 1, "supporting_finding_count": 1},
        evidence=[{"integrity": {"valid": True}}],
        recovery_results=[{"status": "ROLLBACK_SUCCESSFUL", "restored_commit_sha": "bbb", "post_health_ok": True, "post_repro_fixed": True, "post_regression_passed": 6, "post_regression_total": 6}],
        approvals=[{"decision": "APPROVED", "approver_name": "maaz"}],
    )
    assert res["initial"]["passed_executions"] == 1
    assert res["initial"]["total_executions"] == 2
    assert res["post_recovery"]["checks_passed"] == 6
    assert res["post_recovery"]["checks_total"] == 6
