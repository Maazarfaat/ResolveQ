"""Iteration 3 Final Corrective Regression Tests.

Covers every root cause fixed in Iteration 3 without touching live DB or Docker:
- Strict visual recovery screenshot matching (test_id + route + phase + candidate_id + SHA)
- Identical image bytes across distinct phases/revisions preserved separately
- Descriptive HTTP 2xx business-logic defect titles (never "returned HTTP 200")
- Hypothesis evidence relevance (PARTIALLY_VERIFIED reqs never contradict; persistence != merging)
- Generic bounded numeric variation probes + proportional/offset analysis
- Explicit CORS origin allowlist (wildcard '*' rejected)
- Standalone Docker defaults free of sibling TestQ image dependencies
- RecoveryCentre approval form isolation on investigation/candidate switch
"""
from __future__ import annotations

import hashlib
import struct
import zlib
from pathlib import Path
from types import SimpleNamespace

from app.config import settings
from app.main import _build_allowed_origins
from app.services.probe_engine import ProbeSpec
from app.services.autonomous_test_planner import (
    analyze_numeric_variation_results,
    build_numeric_variation_probes,
)
from app.services.report_generator import (
    _extract_verified_screenshots,
    select_visual_recovery_slots,
)
from app.services.report_insights import group_findings_into_defects
from app.worker.browser_incident_runner import _populate_hypothesis_matrix

ROOT = Path(__file__).resolve().parents[2]


def _make_png(rgb: tuple[int, int, int]) -> bytes:
    w, h = 4, 4
    raw = b"".join(b"\x00" + bytes(rgb) * w for _ in range(h))

    def chunk(ctype: bytes, data: bytes) -> bytes:
        crc = zlib.crc32(ctype + data) & 0xFFFFFFFF
        return struct.pack(">I", len(data)) + ctype + data + struct.pack(">I", crc)

    ihdr = struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b"")


def test_visual_recovery_slots_match_exact_test_route_candidate_and_sha(tmp_path: Path):
    inv_id = "inv-vrec-01"
    inv_dir = tmp_path / inv_id / "screenshots"
    inv_dir.mkdir(parents=True)

    home_png = _make_png((240, 240, 240))
    err_png = _make_png((200, 40, 40))
    fixed_png = _make_png((40, 180, 60))

    def save(name: str, data: bytes) -> tuple[str, str]:
        p = inv_dir / name
        p.write_bytes(data)
        return f"{inv_id}/screenshots/{name}", hashlib.sha256(data).hexdigest()

    rel_home_disc, sha_home = save("home_disc.png", home_png)
    rel_home_post, _ = save("home_post.png", home_png)  # identical bytes to discovery homepage!
    rel_nav_fail, sha_err = save("nav_fail.png", err_png)
    rel_nav_blocked, sha_fix = save("nav_blocked.png", fixed_png)
    rel_nav_elig, _ = save("nav_elig.png", fixed_png)
    rel_nav_post, _ = save("nav_post.png", fixed_png)  # identical bytes to candidate!

    orig_sha = "47870d8781aaaa"
    blocked_sha = "2d9b59a17fbbbb"
    restored_sha = "8ee001444acccc"
    blocked_cid = "cand-blocked"
    elig_cid = "cand-eligible"

    evidence_rows = [
        {
            "id": "ev-home-disc",
            "investigation_id": inv_id,
            "kind": "screenshot",
            "title": "Discovery: /",
            "media_type": "image/png",
            "rel_path": rel_home_disc,
            "sha256": sha_home,
            "size_bytes": len(home_png),
            "integrity": {"valid": True},
            "metadata_json": {
                "execution_phase": "browser_discovery",
                "page_url": "/",
                "http_status": 200,
                "commit_sha": orig_sha,
                "captured_at": "2027-01-01T10:00:00Z",
                "screenshot_type": "discovery_overview",
            },
        },
        {
            "id": "ev-home-post",
            "investigation_id": inv_id,
            "kind": "screenshot",
            "title": "HOME-001 post recovery",
            "media_type": "image/png",
            "rel_path": rel_home_post,
            "sha256": sha_home,
            "size_bytes": len(home_png),
            "integrity": {"valid": True},
            "metadata_json": {
                "execution_phase": "post_recovery",
                "test_id": "HOME-001",
                "page_url": "/",
                "http_status": 200,
                "test_result": "PASS",
                "commit_sha": restored_sha,
                "candidate_id": elig_cid,
                "captured_at": "2027-01-01T10:05:00Z",
                "screenshot_type": "post_recovery_capture",
            },
        },
        {
            "id": "ev-nav-fail",
            "investigation_id": inv_id,
            "kind": "screenshot",
            "title": "NAV-002 fail",
            "media_type": "image/png",
            "rel_path": rel_nav_fail,
            "sha256": sha_err,
            "size_bytes": len(err_png),
            "integrity": {"valid": True},
            "metadata_json": {
                "execution_phase": "functional_tests",
                "test_id": "NAV-002",
                "page_url": "/contact.html",
                "http_status": 404,
                "test_result": "FAIL",
                "commit_sha": orig_sha,
                "captured_at": "2027-01-01T10:01:00Z",
                "screenshot_type": "end_of_test",
            },
        },
        {
            "id": "ev-nav-blocked",
            "investigation_id": inv_id,
            "kind": "screenshot",
            "title": "NAV-002 blocked candidate",
            "media_type": "image/png",
            "rel_path": rel_nav_blocked,
            "sha256": sha_fix,
            "size_bytes": len(fixed_png),
            "integrity": {"valid": True},
            "metadata_json": {
                "execution_phase": "candidate_verification",
                "test_id": "NAV-002",
                "page_url": "/contact.html",
                "http_status": 200,
                "test_result": "PASS",
                "commit_sha": blocked_sha,
                "candidate_id": blocked_cid,
                "captured_at": "2027-01-01T10:02:00Z",
                "screenshot_type": "candidate_capture",
            },
        },
        {
            "id": "ev-nav-elig",
            "investigation_id": inv_id,
            "kind": "screenshot",
            "title": "NAV-002 eligible candidate",
            "media_type": "image/png",
            "rel_path": rel_nav_elig,
            "sha256": sha_fix,
            "size_bytes": len(fixed_png),
            "integrity": {"valid": True},
            "metadata_json": {
                "execution_phase": "candidate_verification",
                "test_id": "NAV-002",
                "page_url": "/contact.html",
                "http_status": 200,
                "test_result": "PASS",
                "commit_sha": restored_sha,
                "candidate_id": elig_cid,
                "captured_at": "2027-01-01T10:03:00Z",
                "screenshot_type": "candidate_capture",
            },
        },
        {
            "id": "ev-nav-post",
            "investigation_id": inv_id,
            "kind": "screenshot",
            "title": "NAV-002 post recovery",
            "media_type": "image/png",
            "rel_path": rel_nav_post,
            "sha256": sha_fix,
            "size_bytes": len(fixed_png),
            "integrity": {"valid": True},
            "metadata_json": {
                "execution_phase": "post_recovery",
                "test_id": "NAV-002",
                "page_url": "/contact.html",
                "http_status": 200,
                "test_result": "PASS",
                "commit_sha": restored_sha,
                "candidate_id": elig_cid,
                "captured_at": "2027-01-01T10:06:00Z",
                "screenshot_type": "post_recovery_capture",
            },
        },
    ]

    inv = {"id": inv_id, "current_commit_sha": orig_sha, "browser_map": {"pages": []}}
    tests = [
        {"probe_id": "HOME-001", "phase": "functional_test", "endpoint": "/", "status": "PASS", "commit_sha": orig_sha},
        {"probe_id": "NAV-002", "phase": "functional_test", "endpoint": "/contact.html", "status": "FAIL", "commit_sha": orig_sha},
    ]
    candidates = [
        {"id": blocked_cid, "candidate_commit_sha": blocked_sha, "candidate_tag": "v1.1.0", "status": "ROLLBACK_BLOCKED", "eligible_for_approval": False},
        {"id": elig_cid, "candidate_commit_sha": restored_sha, "candidate_tag": "v1.0.0", "status": "ROLLBACK_SUCCESSFUL", "eligible_for_approval": True},
    ]
    recovery_results = [
        {"candidate_id": elig_cid, "status": "ROLLBACK_SUCCESSFUL", "restored_commit_sha": restored_sha},
    ]

    shots = _extract_verified_screenshots(
        inv=inv,
        evidence_rows=evidence_rows,
        tests=tests,
        candidates=candidates,
        recovery_results=recovery_results,
        include_screenshots=True,
        evidence_root=tmp_path,
    )
    assert shots["embedded_unique"] == 3
    assert len(shots["phase_captures"]) == 6  # all phase provenances preserved separately!

    slots = select_visual_recovery_slots(
        phase_captures=shots["phase_captures"],
        current_tests=tests,
        defect_groups=[],
        candidates=candidates,
        recovery_results=recovery_results,
        current_commit_sha=orig_sha,
    )
    assert slots["target_test_id"] == "NAV-002"
    assert slots["target_route"] == "/contact.html"
    assert slots["before"]["evidence_id"] == "ev-nav-fail"
    assert slots["before"]["commit_sha"] == orig_sha
    assert slots["before"]["http_status"] == 404
    assert slots["candidate"]["evidence_id"] == "ev-nav-elig"  # NOT blocked, NOT homepage!
    assert slots["candidate"]["candidate_id"] == elig_cid
    assert slots["after"]["evidence_id"] == "ev-nav-post"  # NOT homepage, NOT original SHA!
    assert slots["after"]["commit_sha"] == restored_sha


def test_defect_title_avoids_misleading_http_200_label():
    res = group_findings_into_defects(
        [
            {
                "title": "Allocation mismatch",
                "affected_target": "/allocate",
                "category": "APPLICATION_DEFECT",
                "verification_status": "CONFIRMED",
                "observed_behavior": "HTTP 200 — 2/4 assertion(s) failed (allocated_quantity (eq): expected 10, got 20; remaining_stock (eq): expected 40, got 30)",
                "http_method": "POST",
                "source": "probe",
            },
            {
                "title": "Navigation error",
                "affected_target": "/contact.html",
                "category": "NAVIGATION_ERROR",
                "verification_status": "CONFIRMED",
                "observed_behavior": "HTTP 404 Not Found on /contact.html",
                "source": "browser",
            },
        ],
        commit_sha="abc123",
    )
    titles = {d["route"]: d["title"] for d in res["unique_defects"]}
    assert "HTTP 200" not in titles["/allocate"]
    assert "allocated quantity expected 10, got 20" in titles["/allocate"]
    assert titles["/contact.html"] == "Route /contact.html returned HTTP 404"


def test_browser_hypothesis_matrix_respects_partial_requirements_and_unrelated_persistence():
    hyps = [
        SimpleNamespace(
            code="H1",
            title="Tile Merging Logic Error",
            causal_claim="Merging adjacent tiles computes the wrong sum",
            explanation="Tile merge and score calculation may be broken",
            category="frontend",
        ),
        SimpleNamespace(
            code="H2",
            title="Directional Arrow Movement Failure",
            causal_claim="Arrow key movement fails to shift tiles in the requested direction",
            explanation="Keyboard movement logic",
            category="frontend",
        ),
    ]
    exec_results = [
        {
            "test_id": "BRW-KBD-001",
            "title": "Arrow key movement test",
            "target_mechanisms": ["movement", "arrow"],
            "is_generic": False,
            "partial_coverage": False,
            "result": {"status": "PASS", "assertions": []},
            "evidence_ids": [],
        },
        {
            "test_id": "BRW-PERSIST-001",
            "title": "State persistence after reload for tile score",
            "target_mechanisms": ["persistence", "reload"],
            "is_generic": False,
            "partial_coverage": False,
            "result": {"status": "PASS", "assertions": []},
            "evidence_ids": [],
        },
    ]
    requirements = [
        {"id": "R1", "status": "PARTIALLY_VERIFIED", "linked_test_ids": ["BRW-KBD-001"]},
        {"id": "R2", "status": "PASS", "linked_test_ids": ["BRW-PERSIST-001"]},
    ]

    _populate_hypothesis_matrix(hyps, exec_results, reproduced=False, requirements=requirements)
    # BRW-KBD-001 is linked to PARTIALLY_VERIFIED R1 -> MUST be INCONCLUSIVE, never CONTRADICTING!
    assert hyps[1].evidence_matrix_row["BRW-KBD-001"]["status"] == "INCONCLUSIVE"
    assert hyps[1].status != "REJECTED"
    # BRW-PERSIST-001 MUST NOT contradict tile-merging hypothesis H1!
    assert hyps[0].evidence_matrix_row["BRW-PERSIST-001"]["status"] == "NEUTRAL"
    assert hyps[0].status != "REJECTED"


def test_generic_numeric_variation_probes_and_multiplier_analysis():
    spec = ProbeSpec(
        probe_id="repro_1",
        name="Reserve units",
        description="Reserve units via generic API",
        role="reproduction",
        method="POST",
        path="/reserve",
        payload={"sku": "A1", "amount": 8},
        expected_status=[200],
        assertions=[{"field": "reserved", "op": "eq", "value": 8}],
    )
    base_res = {
        "probe_id": "repro_1",
        "outcome": "ASSERTION_FAILED",
        "http_status": 200,
        "request_payload": {"sku": "A1", "amount": 8},
        "response_body": {"reserved": 16, "balance": 24},
        "assertion_details": [{"field": "reserved", "expected": 8, "actual": 16, "passed": False}],
    }
    var_specs = build_numeric_variation_probes([base_res], {"repro_1": spec}, max_probes=2)
    assert len(var_specs) == 2
    assert all(v["spec"].role == "diagnostic" for v in var_specs)
    assert all(v["varied_input"] != 8 and v["varied_input"] > 0 for v in var_specs)

    analysis = analyze_numeric_variation_results(
        base_res,
        [
            (var_specs[0], {"http_status": 200, "response_body": {"reserved": var_specs[0]["varied_input"] * 2}}),
            (var_specs[1], {"http_status": 200, "response_body": {"reserved": var_specs[1]["varied_input"] * 2}}),
        ],
    )
    assert analysis["verdict"] == "proportional_multiplier"
    assert analysis["fields"][0]["multiplier"] == 2.0


def test_cors_allowed_origins_rejects_wildcard(monkeypatch):
    monkeypatch.setattr(settings, "cors_allowed_origins", "https://resolveq.vercel.app, *, https://staging.example.com/")
    origins = _build_allowed_origins()
    assert "https://resolveq.vercel.app" in origins
    assert "https://staging.example.com" in origins
    assert "*" not in origins


def test_standalone_dockerfiles_have_no_testq_dependencies_and_include_libatomic1():
    for df in ("Dockerfile.python-browser", "Dockerfile.node"):
        text = (ROOT / "sandbox" / df).read_text(encoding="utf-8")
        assert "testq-sandbox-" not in text.lower()
        assert "/opt/testq" not in text.lower()
        assert "libatomic1" in text
        assert "resolveq.standalone=\"true\"" in text

    promote = (ROOT / "scripts" / "promote_standalone_sandboxes.ps1").read_text(encoding="utf-8")
    assert "$LASTEXITCODE" in promote
    assert "backup-" in promote


def test_recovery_centre_resets_approval_form_state():
    tsx = (ROOT / "frontend" / "src" / "pages" / "RecoveryCentre.tsx").read_text(encoding="utf-8")
    assert "useEffect" in tsx
    assert "[investigationId]" in tsx
    assert "[selectedCandId]" in tsx
    assert "discount issue" not in tsx.lower()
