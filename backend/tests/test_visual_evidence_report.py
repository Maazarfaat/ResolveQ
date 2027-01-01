"""Iteration 1 regression tests: Visual Evidence Reports & Human-Readable Explanations."""
from __future__ import annotations

import hashlib
from pathlib import Path

from app.services.report_generator import InvestigationReportGenerator

# Minimal valid 1x1 transparent PNG
_TINY_PNG = bytes.fromhex(
    "89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c489"
    "0000000a49444154789c63000100000500010d0a2db40000000049454e44ae426082"
)
# Distinct valid 1x1 red PNG
_TINY_PNG_ALT = bytes.fromhex(
    "89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c489"
    "0000000d49444154789c63f8cfc0f01f00050001ff89993d1d0000000049454e44ae426082"
)


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _base_report(inv_id: str = "inv-visual-1", **inv_overrides) -> dict:
    inv = {
        "id": inv_id,
        "title": "Pre-Finale Baseline Verification",
        "repo_slug": "mdn__beginner-html-site-scripted",
        "repository_identifier": "mdn/beginner-html-site-scripted",
        "mode": "repo_analysis",
        "status": "COMPLETED",
        "recovery_status": "NOT_REQUIRED",
        "current_commit_sha": "1a416e1be4e08baecc24abf8b9a8efcb4bb8737a",
        "branch": "main",
        "incident_description": "Autonomous analysis",
        "expected_behavior": "Application loads cleanly.",
        "reproduced": False,
        "reproduction_attempts": 0,
        "reproduction_failures": 0,
        "started_at": "2027-01-01T10:04:14+00:00",
        "finished_at": "2027-01-01T10:04:46+00:00",
        "active_duration_ms": 31427.0,
    }
    inv.update(inv_overrides)
    return {
        "meta": {"version": "1.2.0", "generated_at": "2027-01-01T10:05:00+00:00"},
        "investigation": inv,
        "agents": [],
        "hypotheses": [],
        "conflicts": [],
        "test_results": [],
        "findings": [],
        "recovery_candidates": [],
        "recovery_approvals": [],
        "recovery_results": [],
        "evidence": [],
        "audit_events": [],
        "timing_breakdown": {"active_duration_ms": 31427.0},
    }


def _write_png(root: Path, rel: str, data: bytes) -> None:
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data)


def test_clean_mode_a_and_privacy_default_excludes_screenshots(tmp_path: Path):
    inv_id = "inv-clean-1"
    rel = f"{inv_id}/functional_tests/HOME-001_screenshot_HOME-001.png"
    _write_png(tmp_path, rel, _TINY_PNG)

    report = _base_report(inv_id)
    report["test_results"] = [
        {"probe_id": "HOME-001", "name": "Homepage loads", "phase": "functional_test", "status": "PASS", "outcome": "PASS", "http_method": "UI", "expected_summary": "provenance=http_specification", "actual_summary": "status=PASS", "duration_ms": 1500}
    ]
    report["findings"] = [
        {"title": "External resource blocked", "verification_status": "SANDBOX_RESTRICTION", "affected_target": "/", "observed_behavior": "Blocked https://fonts.googleapis.com/css", "expected_behavior": "Blocked in sandbox"}
    ]
    report["evidence"] = [
        {"id": "ev-1", "investigation_id": inv_id, "phase": "functional_tests", "kind": "test_screenshot", "title": "HOME-001: screenshot_HOME-001.png", "rel_path": rel, "media_type": "image/png", "size_bytes": len(_TINY_PNG), "sha256": _sha(_TINY_PNG), "integrity": {"valid": True}}
    ]

    html_default = InvestigationReportGenerator.generate_html(report, evidence_root=tmp_path)
    assert "data:image/png;base64," not in html_default
    assert "privacy-conscious default" in html_default
    assert "All executed functional checks passed. Additional incident investigation was unnecessary." in html_default
    assert "Homepage loading test" in html_default
    assert "Sandbox Isolation Restrictions (1)" in html_default
    assert "Zero confirmed application defects" in html_default
    assert "0/0 reproduction" not in html_default.lower()
    # Zero external stylesheet/font CDN references
    assert "<link" not in html_default.lower()
    assert "fonts.googleapis.com/css2" not in html_default.lower()
    assert "window.print()" not in html_default.split("onclick=")[0] or "addEventListener('load'" not in html_default


def test_embed_screenshots_deduplicates_and_preserves_references(tmp_path: Path):
    inv_id = "inv-dedup-1"
    r1 = f"{inv_id}/browser_discovery/homepage.png"
    r2 = f"{inv_id}/functional_tests/HOME-001_screenshot_HOME-001.png"
    r3 = f"{inv_id}/functional_tests/UI-IMG-001_screenshot_UI-IMG-001.png"
    _write_png(tmp_path, r1, _TINY_PNG)
    _write_png(tmp_path, r2, _TINY_PNG)       # identical bytes to r1
    _write_png(tmp_path, r3, _TINY_PNG_ALT)   # unique image

    report = _base_report(inv_id)
    report["test_results"] = [
        {"probe_id": "HOME-001", "name": "Homepage loads", "phase": "functional_test", "status": "PASS", "outcome": "PASS"},
        {"probe_id": "UI-IMG-001", "name": "Image click", "phase": "functional_test", "status": "PASS", "outcome": "PASS"},
    ]
    report["evidence"] = [
        {"id": "ev-home", "investigation_id": inv_id, "phase": "browser_discovery", "kind": "browser_screenshot", "title": "Browser screenshot: homepage.png", "rel_path": r1, "media_type": "image/png", "size_bytes": len(_TINY_PNG), "sha256": _sha(_TINY_PNG), "integrity": {"valid": True}, "metadata_json": {"page_url": "http://127.0.0.1:8080/"}},
        {"id": "ev-h1", "investigation_id": inv_id, "phase": "functional_tests", "kind": "test_screenshot", "title": "HOME-001: screenshot_HOME-001.png", "rel_path": r2, "media_type": "image/png", "size_bytes": len(_TINY_PNG), "sha256": _sha(_TINY_PNG), "integrity": {"valid": True}},
        {"id": "ev-img", "investigation_id": inv_id, "phase": "functional_tests", "kind": "test_screenshot", "title": "UI-IMG-001: screenshot_UI-IMG-001.png", "rel_path": r3, "media_type": "image/png", "size_bytes": len(_TINY_PNG_ALT), "sha256": _sha(_TINY_PNG_ALT), "integrity": {"valid": True}},
    ]

    html_out = InvestigationReportGenerator.generate_html(
        report, include_screenshots=True, evidence_root=tmp_path
    )
    assert html_out.count("data:image/png;base64,") == 2  # 2 unique imgs, no duplicate data-shot-src URI
    assert "Embedded 2 unique SHA-256-verified PNG screenshot(s)" in html_out
    assert "1 duplicate reference(s) deduplicated" in html_out
    assert "Identical image bytes shared by 2 context(s)" in html_out
    assert "HOME-001" in html_out
    assert "UI-IMG-001" in html_out
    assert "end-of-test state" in html_out


def test_security_blocks_traversal_wrong_owner_missing_and_bad_checksum(tmp_path: Path):
    inv_id = "inv-sec-1"
    other_id = "inv-other"
    _write_png(tmp_path, f"{other_id}/secret.png", _TINY_PNG)
    _write_png(tmp_path, f"{inv_id}/tampered.png", _TINY_PNG)
    _write_png(tmp_path, f"{inv_id}/not_a_png.png", b"<html><script>alert(1)</script></html>")

    svg_file = tmp_path / inv_id / "evil.svg"
    svg_file.parent.mkdir(parents=True, exist_ok=True)
    svg_file.write_text("<svg onload=alert(1)></svg>", encoding="utf-8")

    report = _base_report(inv_id)
    report["evidence"] = [
        {"id": "ev-miss", "investigation_id": inv_id, "phase": "functional_tests", "kind": "test_screenshot", "title": "Missing shot", "rel_path": f"{inv_id}/missing.png", "media_type": "image/png", "size_bytes": len(_TINY_PNG), "sha256": _sha(_TINY_PNG), "integrity": {"valid": True}},
        {"id": "ev-badsha", "investigation_id": inv_id, "phase": "functional_tests", "kind": "test_screenshot", "title": "Tampered shot", "rel_path": f"{inv_id}/tampered.png", "media_type": "image/png", "size_bytes": len(_TINY_PNG), "sha256": "0" * 64, "integrity": {"valid": True}},
        {"id": "ev-trav", "investigation_id": inv_id, "phase": "functional_tests", "kind": "test_screenshot", "title": "Traversal shot", "rel_path": f"{inv_id}/../{other_id}/secret.png", "media_type": "image/png", "size_bytes": len(_TINY_PNG), "sha256": _sha(_TINY_PNG), "integrity": {"valid": True}},
        {"id": "ev-owner", "investigation_id": other_id, "phase": "functional_tests", "kind": "test_screenshot", "title": "Wrong owner", "rel_path": f"{other_id}/secret.png", "media_type": "image/png", "size_bytes": len(_TINY_PNG), "sha256": _sha(_TINY_PNG), "integrity": {"valid": True}},
        {"id": "ev-svg", "investigation_id": inv_id, "phase": "functional_tests", "kind": "test_screenshot", "title": "SVG shot", "rel_path": f"{inv_id}/evil.svg", "media_type": "image/svg+xml", "size_bytes": 28, "sha256": _sha(b"<svg onload=alert(1)></svg>"), "integrity": {"valid": True}},
        {"id": "ev-magic", "investigation_id": inv_id, "phase": "functional_tests", "kind": "test_screenshot", "title": "Fake PNG", "rel_path": f"{inv_id}/not_a_png.png", "media_type": "image/png", "size_bytes": 38, "sha256": _sha(b"<html><script>alert(1)</script></html>"), "integrity": {"valid": True}},
    ]

    html_out = InvestigationReportGenerator.generate_html(
        report, include_screenshots=True, evidence_root=tmp_path
    )
    assert "data:image/png;base64," not in html_out
    assert "data:image/svg" not in html_out
    assert "Unavailable or unverified screenshot(s) (6)" in html_out
    assert "SHA-256 checksum verification failed" in html_out
    assert "missing from evidence storage" in html_out
    assert "different investigation" in html_out
    assert "not a valid PNG image signature" in html_out


def test_partial_coverage_automation_error_and_pending_states():
    report = _base_report(
        "inv-partial",
        mode="report_incident",
        recovery_status="INSUFFICIENT_EVIDENCE",
        verification_audit={
            "verdict": "INSUFFICIENT_INVESTIGATION_COVERAGE",
            "requirement_coverage": {
                "verdict": "INSUFFICIENT_INVESTIGATION_COVERAGE",
                "total_requirements": 5,
                "passed": 3,
                "verified_requirements": 3,
                "failed": 0,
                "partially_verified": 2,
                "not_executed": 0,
                "unsupported": 0,
                "coverage_pct": 60.0,
            },
            "requirements": [
                {"id": "R1", "statement": "Keys move tiles", "status": "PASS", "linked_test_ids": ["BRW-KBD-001"]},
                {"id": "R2", "statement": "Equal tiles merge", "status": "PARTIALLY_VERIFIED", "linked_test_ids": ["BRW-CALC-001"]},
            ],
        },
    )
    report["test_results"] = [
        {"probe_id": "BRW-LOAD-001", "name": "Load", "phase": "experiment", "status": "PASS", "outcome": "PASS"},
        {"probe_id": "BRW-ERR-001", "name": "Broken selector", "phase": "experiment", "status": "ERROR", "outcome": "ERROR", "actual_summary": "Element not found"},
    ]
    report["recovery_candidates"] = [
        {"id": "c1", "candidate_commit_sha": "aaa1111", "candidate_short_sha": "aaa1111", "candidate_tag": "v1.0.0", "status": "AWAITING_APPROVAL", "eligible_for_approval": True, "repro_fixed": True, "regression_passed": 4, "regression_total": 4, "independent_regression_count": 2, "comparison_matrix": []}
    ]
    html_out = InvestigationReportGenerator.generate_html(report)
    assert "Automation Failures (1)" in html_out
    assert "60%" in html_out
    assert "Recovery Successful" not in html_out
    assert "Not Deployed" in html_out
    assert "Candidate verification vs. executed recovery" in html_out


def test_no_safe_candidate_and_xss_secret_escaping_and_print():
    long_token = "A" * 220
    report = _base_report(
        "inv-xss",
        mode="report_incident",
        status="HUMAN_INTERVENTION_REQUIRED",
        recovery_status="NO_SAFE_CANDIDATE",
        title="<img src=x onerror=alert(1)> " + long_token,
        incident_description="api_key=supersecret12345 <script>bad()</script>",
    )
    html_out = InvestigationReportGenerator.generate_html(report, auto_print=True)
    assert "<img src=x onerror=alert(1)>" not in html_out
    assert "&lt;img src=x onerror=alert(1)&gt;" in html_out
    assert "<script>bad()</script>" not in html_out
    assert "supersecret12345" not in html_out
    assert "No Safe Recovery Candidate" in html_out
    assert "@page { size: A4; margin: 12mm; }" in html_out
    assert "window.print();" in html_out


def test_recovery_successful_shows_plain_comparison_and_source_preservation():
    report = _base_report(
        "inv-rec-ok",
        mode="report_incident",
        status="COMPLETED",
        recovery_status="ROLLBACK_SUCCESSFUL",
        current_commit_sha="c7973596ab5221d04a5a0776e655407b351618ba",
        reproduced=True,
        reproduction_attempts=3,
        reproduction_failures=3,
    )
    report["test_results"] = [
        {"probe_id": "repro_1", "name": "Allocate SKU-A", "phase": "reproduction", "http_method": "POST", "endpoint": "/allocate", "http_status": 200, "status": "FAIL", "outcome": "ASSERTION_FAILED", "request_payload": {"sku": "SKU-A", "quantity": 10}, "response_body": {"allocated_quantity": 20}},
        {"probe_id": "repro_1", "name": "Allocate SKU-A", "phase": "candidate_verification", "candidate_id": "cand-ok", "http_method": "POST", "endpoint": "/allocate", "http_status": 200, "status": "PASS", "outcome": "PASS", "request_payload": {"sku": "SKU-A", "quantity": 10}, "response_body": {"allocated_quantity": 10}},
    ]
    report["recovery_candidates"] = [
        {
            "id": "cand-ok",
            "candidate_commit_sha": "c7cf822809dd46ac05e819caa2f67bb1f8bd694e",
            "candidate_short_sha": "c7cf822809",
            "candidate_tag": "v1.0.0",
            "status": "ROLLBACK_SUCCESSFUL",
            "eligible_for_approval": True,
            "repro_fixed": True,
            "regression_passed": 6,
            "regression_total": 6,
            "independent_regression_count": 3,
            "comparison_matrix": [{"probe_id": "repro_1", "name": "Allocate SKU-A", "outcome": "FIXED"}],
        }
    ]
    report["recovery_approvals"] = [
        {"decision": "APPROVED", "approver_name": "Reviewer", "bound_commit_sha": "c7cf822809", "comment": "Approved", "decided_at": "2026-12-25T17:37:46+00:00"}
    ]
    report["recovery_results"] = [
        {"candidate_id": "cand-ok", "status": "ROLLBACK_SUCCESSFUL", "previous_commit_sha": "c7973596ab", "restored_commit_sha": "c7cf822809", "post_regression_passed": 6, "post_regression_total": 6, "summary": "Restored OK"}
    ]
    html_out = InvestigationReportGenerator.generate_html(report)
    assert "Recovery Successful" in html_out
    assert "allocated_quantity" in html_out
    assert "20" in html_out and "10" in html_out
    assert "Original source repository remains unchanged" in html_out
    assert "6/6" in html_out


def test_api_html_endpoint_defaults_to_no_screenshots():
    from fastapi.testclient import TestClient
    from app.main import app

    inv_id = "4c1ffd5f-3a18-46b9-8873-c5031cdd38fe"
    with TestClient(app) as client:
        r_default = client.get(f"/api/investigations/{inv_id}/report/html")
        if r_default.status_code == 404:
            return  # skip cleanly on fresh empty DB
        assert r_default.status_code == 200
        assert "data:image/png;base64," not in r_default.text
        assert "privacy-conscious default" in r_default.text

        r_json = client.get(f"/api/investigations/{inv_id}/report")
        assert r_json.status_code == 200
        data = r_json.json()
        assert data["meta"]["version"] == "1.2.0"
        assert "investigation" in data
        assert "evidence" in data

