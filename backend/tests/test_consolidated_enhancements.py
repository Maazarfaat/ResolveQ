"""Unit tests for the consolidated real-world investigation & recovery enhancements."""
from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.services.browser_incident_planner import plan_browser_incident_tests
from app.services.failure_taxonomy import classify_browser_failure, is_shared_automation_failure
from app.services.functional_test_generator import generate_functional_tests
from app.services.report_generator import InvestigationReportGenerator, _sanitize_text
from resolveq_browser.dialogs import DialogController, is_destructive_dialog
from resolveq_browser.schemas import (
    ApplicationMap,
    Element,
    ImageRecord,
    Observation,
    PageRecord,
    SelectorCandidate,
)
from resolveq_browser.test_schemas import UIAssertion, UITestDefinition, UITestStep


# ---------------------------------------------------------------------------
# 1. Report Generator: URL preservation + path redaction + metrics + dialog audit
# ---------------------------------------------------------------------------

def test_sanitize_text_preserves_urls_and_redacts_spaced_windows_paths():
    sample = (
        "Loaded http://127.0.0.1:8001/health and https://github.com/mdn/beginner-html-site-scripted "
        "plus ws://127.0.0.1:3001/ws from C:\\Users\\First Last\\OneDrive\\Desktop\\ResolveQ\\app.py "
        "and C:/Users/Alice Bob/secret.env and /home/alice/key.pem"
    )
    out = _sanitize_text(sample)
    assert "http://127.0.0.1:8001/health" in out
    assert "https://github.com/mdn/beginner-html-site-scripted" in out
    assert "ws://127.0.0.1:3001/ws" in out
    assert "htt<local-path-redacted>" not in out
    assert "First Last" not in out
    assert "Alice Bob" not in out
    assert "/home/alice" not in out
    assert "<local-path-redacted>" in out


def test_report_separates_unique_and_repeated_tests_and_avoids_legacy_label():
    report = {
        "meta": {"generated_at": "2026-12-26T00:00:00Z"},
        "investigation": {
            "id": "inv-test-1",
            "title": "Sample Frontend Run",
            "mode": "repo_analysis",
            "repo_slug": "owner__app",
            "status": "COMPLETED",
            "recovery_status": "NOT_REQUIRED",
            "browser_map": {
                "pages": [{"url": "http://127.0.0.1:8080/"}],
                "dialogs": [{"type": "prompt", "message": "Enter label", "trigger": "page_load", "action": "accept", "input": "ResolveQ Test User", "limit_hit": False}],
            },
        },
        "agents": [],
        "hypotheses": [{"code": "H1", "title": "Check", "status": "INCONCLUSIVE", "explanation": "x"}],
        "evidence_matrix": {"is_legacy_matrix": True, "columns": [], "rows": []},
        "test_results": [
            {"probe_id": "HOME-001", "name": "Home", "phase": "functional_test", "status": "PASS"},
            {"probe_id": "HOME-001", "name": "Home", "phase": "candidate_verification", "status": "PASS"},
            {"probe_id": "UI-BTN-001", "name": "Btn", "phase": "functional_test", "status": "PASS"},
        ],
        "findings": [],
        "evidence": [],
    }
    html_out = InvestigationReportGenerator.generate_html(report)
    assert "Unique Tests:</strong> 2" in html_out
    assert "Current-Revision Runs:</strong> 2" in html_out
    assert "Candidate Runs:</strong> 1" in html_out
    assert "legacy run" not in html_out.lower()
    assert "JavaScript Dialog Audit (1)" in html_out
    assert "ResolveQ Test User" in html_out


# ---------------------------------------------------------------------------
# 2. DialogController & Observation schema
# ---------------------------------------------------------------------------

def test_observation_accepts_dialog_kinds():
    o1 = Observation(run_id="r1", session_id="s1", page_url="http://127.0.0.1:8080/", kind="dialog_handled", message="ok")
    o2 = Observation(run_id="r1", session_id="s1", page_url="http://127.0.0.1:8080/", kind="automation_dialog_limit", message="cap")
    assert o1.kind == "dialog_handled"
    assert o2.kind == "automation_dialog_limit"


def _fake_dialog(dtype: str, message: str):
    d = MagicMock()
    d.type = dtype
    d.message = message
    d.accept = AsyncMock()
    d.dismiss = AsyncMock()
    return d


def test_dialog_controller_prompt_destructive_confirm_limit_and_resilience():
    assert is_destructive_dialog("Delete all records permanently?")
    assert not is_destructive_dialog("Continue to next step?")

    def _boom(_k, _m):
        raise RuntimeError("observer failure must never block dialog!")

    ctrl = DialogController(on_observe=_boom, max_dialogs=3)

    async def _run():
        p = _fake_dialog("prompt", "Enter your name")
        await ctrl.handle(p)
        p.accept.assert_awaited_once_with("ResolveQ Test User")

        c_bad = _fake_dialog("confirm", "Permanently delete this account?")
        await ctrl.handle(c_bad)
        c_bad.dismiss.assert_awaited_once()
        c_bad.accept.assert_not_awaited()

        c_ok = _fake_dialog("confirm", "Switch view mode?")
        await ctrl.handle(c_ok)
        c_ok.accept.assert_awaited_once()

        a_over = _fake_dialog("alert", "Looping alert")
        await ctrl.handle(a_over)
        a_over.dismiss.assert_awaited_once()

    asyncio.run(_run())
    assert ctrl.limit_hit is True
    assert ctrl.handled[0]["action"] == "accept"
    assert ctrl.handled[1]["action"] == "dismiss_destructive"
    assert ctrl.handled[2]["action"] == "accept"
    assert ctrl.handled[3]["action"] == "dismiss_limit"


# ---------------------------------------------------------------------------
# 3. Failure taxonomy & early candidate abort
# ---------------------------------------------------------------------------

def test_failure_taxonomy_classifications():
    assert classify_browser_failure("net::ERR_BLOCKED_BY_CLIENT.Inspector", obs_kind="request_failed") == "SANDBOX_RESTRICTION"
    assert classify_browser_failure("Navigation timeout: Page.goto: Timeout 8000ms exceeded") == "NAVIGATION_TIMEOUT"
    assert classify_browser_failure("pydantic ValidationError: dialog_handled") == "BROWSER_AUTOMATION_ERROR"
    assert classify_browser_failure("ModuleNotFoundError: No module named 'foo'") == "DEPENDENCY_FAILURE"
    assert classify_browser_failure("Observed HTTP 404 on /missing", obs_kind="navigation_error") == "APPLICATION_DEFECT"
    assert is_shared_automation_failure([
        {"failure_category": "NAVIGATION_TIMEOUT"},
        {"failure_category": "NAVIGATION_TIMEOUT"},
    ]) is True
    assert is_shared_automation_failure([
        {"failure_category": "APPLICATION_DEFECT"},
        {"failure_category": "APPLICATION_DEFECT"},
    ]) is False


# ---------------------------------------------------------------------------
# 4. Extended UI test schemas & generators
# ---------------------------------------------------------------------------

def test_extended_ui_test_schemas_validate():
    t = UITestDefinition(
        id="UI-EXT-001",
        type="ui",
        title="Prompt update persists across reload",
        steps=[
            UITestStep(action="goto", target="/"),
            UITestStep(action="handle_dialog", value="Alice"),
            UITestStep(action="click", target="button"),
            UITestStep(action="reload"),
        ],
        expected=[
            UIAssertion(assertion="storage_key_equals", expected="local:profile=Alice"),
            UIAssertion(assertion="image_src_changed"),
            UIAssertion(assertion="no_page_errors"),
            UIAssertion(assertion="no_horizontal_overflow"),
            UIAssertion(assertion="dialog_seen", expected="prompt"),
        ],
    )
    assert len(t.steps) == 4
    with pytest.raises(Exception):
        UIAssertion(assertion="storage_key_equals", expected="missing_equals")


def test_functional_test_generator_includes_dynamic_storage_button_image_and_layout():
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
                buttons=[Element(tag="button", text="Switch profile", selectors=[SelectorCandidate(strategy="css", value="button")])],
                images=[ImageRecord(src="http://127.0.0.1:8080/logo.png", alt="logo", natural_width=128, natural_height=128, broken=False, interactive=True, selector="img")],
                storage_keys={"local": ["profile_name"], "session": []},
                viewport_overflow={"desktop": False, "mobile": False},
            )
        ],
    )
    tests = generate_functional_tests(amap, has_root_route=True)
    ids = {t["test_id"]: t for t in tests}
    assert "HOME-001" in ids
    assert "UI-BTN-001" in ids and ids["UI-BTN-001"]["smoke_only"] is True
    assert "UI-PERSIST-001" in ids and ids["UI-PERSIST-001"]["smoke_only"] is False
    assert "UI-IMG-001" in ids and ids["UI-IMG-001"]["smoke_only"] is True
    assert "UI-RESP-001" in ids


def test_browser_incident_planner_is_dynamic_and_rejects_arbitrary_code():
    amap = ApplicationMap(
        run_id="r2",
        session_id="s2",
        base_url="http://127.0.0.1:8080",
        pages=[
            PageRecord(
                url="http://127.0.0.1:8080/",
                depth=0,
                navigation="ok",
                status=200,
                buttons=[Element(tag="button", text="Rename badge", selectors=[SelectorCandidate(strategy="css", value="button")])],
                storage_keys={"local": ["badge"], "session": []},
                dialogs=[{"type": "prompt", "message": "Enter badge"}],
            )
        ],
        dialogs=[{"type": "prompt", "message": "Enter badge"}],
    )

    class _EvilProvider:
        async def complete(self, *_a, **_kw):
            r = MagicMock()
            r.ok = True
            r.model = "mock"
            r.text = '{"tests":[{"id":"EVIL-1","title":"exec","steps":[{"action":"eval_js","target":"alert(1)"}],"expected":[{"assertion":"page_loaded"}]}]}'
            return r

    res = asyncio.run(plan_browser_incident_tests(
        _EvilProvider(),
        app_map=amap,
        incident_description="Clicking Rename badge may not update the heading or retain the badge after refreshing.",
        expected_behavior="Heading updates and refreshing preserves the stored value.",
    ))
    ids = [t["test_id"] for t in res["planned"]]
    assert "BRW-REPRO-001" in ids
    assert "BRW-PERSIST-001" in ids
    assert "EVIL-1" not in ids
    assert len(res["rejected"]) == 1
