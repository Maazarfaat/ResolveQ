"""Unit tests for requirement extraction, source indexing, safe browser actions, matrix & reports."""
from __future__ import annotations

import asyncio
from pathlib import Path

from app.models.investigation import Hypothesis
from app.services.browser_incident_planner import plan_browser_incident_tests
from app.services.report_generator import InvestigationReportGenerator
from app.services.requirement_engine import (
    compute_requirement_coverage,
    evaluate_requirements_from_tests,
    extract_requirements,
)
from app.services.source_code_inspector import build_source_index
from app.worker.browser_incident_runner import _populate_hypothesis_matrix
from resolveq_browser.schemas import ApplicationMap, Element, PageRecord, SelectorCandidate
from resolveq_browser.test_schemas import UIAssertion, UITestDefinition, UITestStep


def _load_runner_helpers():
    import json
    import re
    ns = {"re": re, "json": json}
    src = Path(__file__).resolve().parents[1] / "resolveq_browser" / "test_runner.py"
    code = src.read_text(encoding="utf-8")
    # Load only the pure safe helper block above `class PlaywrightTestRunner:` (no playwright import on host)
    head = code.split("class PlaywrightTestRunner:", 1)[0]
    slice_start = head.index("_SAFE_KEYS =")
    exec(head[slice_start:], ns)
    return ns["_is_safe_key"], ns["_safe_calc"]


def test_extract_requirements_and_honest_verdict_when_generic_only():
    reqs = extract_requirements(
        "Investigate keyboard arrow keys, merging, scoring, and reset.",
        "Arrow keys move tiles.\nEqual tiles merge correctly (2 + 2 = 4).\nScore increases by merged value.\nNew Game resets score to 0.\nRefresh preserves unfinished board.",
    )
    assert len(reqs) >= 4
    cats = {r["category"] for r in reqs}
    assert "keyboard_input" in cats
    assert "calculation" in cats
    assert "reset" in cats
    assert "storage_persistence" in cats

    # Only generic homepage & overflow checks pass -> MUST return INSUFFICIENT_INVESTIGATION_COVERAGE!
    generic_results = [
        {"test_id": "BRW-LOAD-001", "is_generic": True, "requirement_ids": [], "result": {"status": "PASS"}},
        {"test_id": "BRW-REG-001", "is_generic": True, "requirement_ids": [], "result": {"status": "PASS"}},
    ]
    evaluated = evaluate_requirements_from_tests(reqs, generic_results)
    cov = compute_requirement_coverage(evaluated, generic_results)
    assert cov["verdict"] == "INSUFFICIENT_INVESTIGATION_COVERAGE"
    assert cov["verified_requirements"] == 0
    assert cov["generic_checks_passed"] == 2
    assert cov["coverage_pct"] == 0.0


def test_unsupported_capability_blocks_not_reproduced():
    reqs = extract_requirements(
        "Verify WebGL shader rendering and OAuth SSO login flow.",
        "WebGL canvas renders shaders accurately.",
    )
    assert any(r["status"] == "UNSUPPORTED" for r in reqs)
    cov = compute_requirement_coverage(reqs, [])
    assert cov["verdict"] == "INSUFFICIENT_INVESTIGATION_COVERAGE"
    assert cov["unsupported"] >= 1


def test_source_index_detects_js_prototype_keydown_storage_and_math(tmp_path: Path):
    js = tmp_path / "manager.js"
    js.write_text(
        "Manager.prototype.move = function(dir) {\n"
        "  this.score += mergedValue;\n"
        "  localStorage.setItem('boardState', JSON.stringify(this.grid));\n"
        "  document.addEventListener('keydown', function(e) {});\n"
        "};\n"
        "Manager.prototype.restart = function() {\n"
        "  this.score = 0;\n"
        "  document.querySelector('.score-container');\n"
        "};\n",
        encoding="utf-8",
    )
    idx = build_source_index(tmp_path, query_text="keydown score restart")
    syms = {e["symbol"]: e for e in idx}
    assert "Manager.move" in syms
    assert "Manager.restart" in syms
    assert "keyboard_handler" in syms["Manager.move"]["behavior_tags"]
    assert "storage_rw" in syms["Manager.move"]["behavior_tags"]
    assert "arithmetic" in syms["Manager.move"]["behavior_tags"]
    assert "boardState" in syms["Manager.move"]["storage_keys"]
    assert ".score-container" in syms["Manager.restart"]["selectors"]


def test_safe_calc_and_safe_keys_and_new_schemas():
    _is_safe_key, _safe_calc = _load_runner_helpers()
    assert _safe_calc({"op": "add", "inputs": [20, 8], "expected": 28})[0] is True
    assert _safe_calc({"op": "add", "inputs": [2, 2], "expected": 5})[0] is False
    assert _safe_calc({"op": "pct_discount", "inputs": [100, 15], "expected": 85})[0] is True
    assert _safe_calc({"op": "mul", "inputs": [4, 2], "expected": 8})[0] is True
    assert _safe_calc({"op": "div", "inputs": [10, 0], "expected": 0})[0] is False
    assert _safe_calc({"op": "eval_evil", "inputs": [1, 2], "expected": 3})[0] is False

    assert _is_safe_key("ArrowLeft") is True
    assert _is_safe_key("Enter") is True
    assert _is_safe_key("a") is True
    assert _is_safe_key("Control+Shift+I;rm") is False

    td = UITestDefinition(
        id="BRW-KBD-TEST",
        type="ui",
        title="Verify keys and numeric delta",
        steps=[
            UITestStep(action="goto", target="/"),
            UITestStep(action="capture_dom_state", value="before"),
            UITestStep(action="read_numeric_value", target=".score", value="s0"),
            UITestStep(action="key_sequence", value="ArrowLeft,ArrowRight"),
            UITestStep(action="read_numeric_value", target=".score", value="s1"),
            UITestStep(action="capture_dom_state", value="after"),
        ],
        expected=[
            UIAssertion(assertion="assert_state_change", expected="before->after"),
            UIAssertion(assertion="assert_numeric_delta", expected="s0->s1:>=0"),
        ],
    )
    assert len(td.steps) == 6


def test_planner_generates_targeted_tests_for_keyboard_calc_reset_and_persistence():
    amap = ApplicationMap(
        run_id="r1",
        session_id="s1",
        base_url="http://127.0.0.1:8080",
        pages=[
            PageRecord(
                url="http://127.0.0.1:8080/",
                depth=0,
                navigation="ok",
                status=200,
                buttons=[Element(tag="a", text="New Game", selectors=[SelectorCandidate(strategy="css", value="a.restart-button")])],
                numeric_containers=[{"text": "0", "class_name": "score-container", "selector": ".score-container"}],
                storage_keys={"local": ["boardState"], "session": []},
            )
        ],
    )
    src_idx = [{"file": "js/app.js", "symbol": "move", "behavior_tags": ["keyboard_handler", "arithmetic"], "events": ["keydown"], "selectors": [".score-container"]}]
    reqs = extract_requirements(
        "Test arrow keys, score calculation, reset, and reload persistence.",
        "Arrow keys move items. Score updates by merged value. New Game resets score. Refresh preserves board.",
        source_index=src_idx,
        app_map=amap,
    )
    plan = asyncio.run(plan_browser_incident_tests(
        None,
        app_map=amap,
        incident_description="Test arrow keys, score calculation, reset, and reload persistence.",
        expected_behavior="Arrow keys move items. Score updates by merged value. New Game resets score. Refresh preserves board.",
        requirements=reqs,
        source_index=src_idx,
    ))
    by_id = {t["test_id"]: t for t in plan["planned"]}
    assert "BRW-KBD-001" in by_id and not by_id["BRW-KBD-001"]["is_generic"]
    assert "BRW-CALC-001" in by_id and by_id["BRW-CALC-001"]["partial_coverage"] is True
    assert "BRW-RESET-001" in by_id
    assert "BRW-PERSIST-001" in by_id
    assert by_id["BRW-LOAD-001"]["is_generic"] is True


def test_hypothesis_matrix_populated_genuinely():
    h1 = Hypothesis(id="h1", investigation_id="i1", code="H1", title="Score Calculation Logic", causal_claim="Score fails to update", category="calculation", status="PROPOSED")
    h2 = Hypothesis(id="h2", investigation_id="i1", code="H2", title="Storage Persistence Issue", causal_claim="localStorage lost on reload", category="storage", status="PROPOSED")
    exec_results = [
        {"test_id": "BRW-LOAD-001", "title": "Load", "is_generic": True, "target_mechanisms": ["availability"], "result": {"status": "PASS", "assertions": []}},
        {"test_id": "BRW-CALC-001", "title": "Score delta check", "is_generic": False, "partial_coverage": True, "target_mechanisms": ["score", "calc"], "result": {"status": "PASS", "assertions": []}},
        {"test_id": "BRW-PERSIST-001", "title": "Storage reload", "is_generic": False, "target_mechanisms": ["storage", "localstorage", "reload"], "result": {"status": "FAIL", "error": "mismatch", "assertions": []}},
    ]
    _populate_hypothesis_matrix([h1, h2], exec_results, reproduced=True)
    assert h1.evidence_matrix_row["BRW-LOAD-001"]["status"] == "NEUTRAL"
    assert h1.evidence_matrix_row["BRW-CALC-001"]["status"] == "INCONCLUSIVE"
    assert h2.evidence_matrix_row["BRW-PERSIST-001"]["status"] == "SUPPORTING"
    assert h2.status == "SUPPORTED"


def test_report_renders_requirement_coverage_and_state_evidence():
    report = {
        "meta": {"generated_at": "2026-12-26T00:00:00Z"},
        "investigation": {
            "id": "rep-cov-1",
            "title": "Coverage Report",
            "mode": "report_incident",
            "repo_slug": "owner__app",
            "status": "COMPLETED",
            "recovery_status": "INSUFFICIENT_EVIDENCE",
            "verification_audit": {
                "verdict": "INSUFFICIENT_INVESTIGATION_COVERAGE",
                "requirement_coverage": {
                    "verdict": "INSUFFICIENT_INVESTIGATION_COVERAGE",
                    "total_requirements": 2,
                    "passed": 1,
                    "failed": 0,
                    "partially_verified": 1,
                    "not_executed": 0,
                    "unsupported": 0,
                    "coverage_pct": 50.0,
                    "generic_checks_passed": 2,
                    "generic_checks_total": 2,
                },
                "requirements": [
                    {"id": "R1", "statement": "Arrow keys move state", "component": "app.js:1", "status": "PASS", "expected_value": "changed", "actual_value": "changed", "linked_test_ids": ["BRW-KBD-001"]},
                    {"id": "R2", "statement": "2+2=4 formula", "component": "app.js:9", "status": "PARTIALLY_VERIFIED", "expected_value": "delta>=0", "actual_value": "0->4", "linked_test_ids": ["BRW-CALC-001"]},
                ],
                "state_evidence": [
                    {
                        "test_id": "BRW-REPRO-001",
                        "title": "Button dialog check",
                        "status": "PASS",
                        "captured_values": {"heading_before": "Hello", "heading_after": "Hello, ResolveQ Updated User"},
                        "state_trace": [{"label": "initial_loaded", "headings": ["Hello"], "numericEls": [], "local": {"name": "ResolveQ Test User"}}],
                    }
                ],
                "dialogs_audit": [
                    {"source_phase": "discovery", "type": "prompt", "message": "Enter name", "trigger": "page_load", "action": "accept", "input": "ResolveQ Test User", "limit_hit": False},
                    {"source_phase": "BRW-REPRO-001", "type": "prompt", "message": "Enter name", "trigger": "click:button", "action": "accept", "input": "ResolveQ Updated User", "limit_hit": False},
                ],
            },
        },
        "agents": [],
        "hypotheses": [],
        "test_results": [],
        "findings": [],
        "evidence": [],
    }
    html_out = InvestigationReportGenerator.generate_html(report)
    assert "Requirement Coverage &amp; Honest Verdict" in html_out or "Requirement Coverage & Honest Verdict" in html_out
    assert "INSUFFICIENT_INVESTIGATION_COVERAGE" in html_out
    assert "ResolveQ Updated User" in html_out
    assert "Before / After Browser State & Value Evidence" in html_out
    assert "heading_after" in html_out


def test_wrapped_lines_and_persistence_priority_and_leaf_numeric():
    from app.services.browser_incident_planner import _find_primary_numeric
    from app.worker.browser_incident_runner import _is_automation_error

    reqs = extract_requirements(
        "Investigate gameplay.",
        "Arrow keys should move tiles in the corresponding direction.\n\n"
        "Equal tiles should merge into a tile with twice their value.\n\n"
        "The score should increase by the value of merged tiles.\n\n"
        "Starting a new game should reset the score to zero and\n"
        "initialize two tiles.\n\n"
        "Refreshing should preserve the current board and score.",
    )
    assert len(reqs) == 5
    cats = [r["category"] for r in reqs]
    assert cats == ["keyboard_input", "calculation", "calculation", "reset", "storage_persistence"]
    assert "initialize two tiles" in reqs[3]["statement"]

    # Automation / selector errors NEVER establish reproduced defects
    assert _is_automation_error({"status": "ERROR", "error": "Element not found"}) is True
    assert _is_automation_error({"status": "FAIL", "error": "Ambiguous selector match: found 2 matching elements"}) is True
    assert _is_automation_error({"status": "FAIL", "error": "Assertion failed: expected 0, got 12"}) is False

    # Leaf numeric selection ignores wrapper .scores-container & .best-container
    amap = ApplicationMap(
        run_id="r", session_id="s", base_url="http://127.0.0.1:8080",
        pages=[PageRecord(
            url="http://127.0.0.1:8080/", depth=0, navigation="ok", status=200,
            numeric_containers=[
                {"text": "0 0", "class_name": "scores-container", "selector": ".scores-container", "is_leaf": False},
                {"text": "0", "class_name": "score-container", "selector": ".score-container", "is_leaf": True},
                {"text": "0", "class_name": "best-container", "selector": ".best-container", "is_leaf": True},
            ],
        )],
    )
    picked = _find_primary_numeric(amap)
    assert picked is not None and picked["selector"] == ".score-container"


def test_recovery_agent_does_not_claim_new_regression_when_shared():
    from app.agents.recovery_agent import run_recovery_agent
    env = asyncio.run(run_recovery_agent(
        None,
        current_commit="aaaaaaaaaa",
        candidate_commit="bbbbbbbbbb",
        repro_fixed=False,
        health_ok=True,
        regression_passed=5,
        regression_failed=1,
        regression_total=6,
        new_regressions=[],
    ))
    assert "0 newly introduced regressions" in env.output["rationale"]
    assert "introduces 1 regression" not in env.output["rationale"]

