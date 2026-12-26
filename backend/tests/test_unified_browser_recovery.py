"""Tests for unified Mode A browser recovery, JS dialog handling, and honest recovery states."""
from __future__ import annotations

import pytest

from app.models.investigation import RecoveryStatus
from app.services.browser_recovery import (
    compute_browser_regression_coverage,
    compute_browser_suite_digest,
)
from app.services.functional_test_generator import generate_functional_tests
from resolveq_browser.dialogs import DialogController
from resolveq_browser.schemas import ApplicationMap, DiscoveryLimits, PageRecord


class _FakeDialog:
    def __init__(self, dtype: str, message: str):
        self.type = dtype
        self.message = message
        self.accepted_with = None
        self.dismissed = False

    async def accept(self, text=None):
        self.accepted_with = text if text is not None else True

    async def dismiss(self):
        self.dismissed = True


@pytest.mark.asyncio
async def test_dialog_controller_accepts_prompts_with_bounded_inputs():
    obs = []
    ctrl = DialogController(on_observe=lambda k, m: obs.append((k, m)), max_dialogs=3)

    d1 = _FakeDialog("prompt", "Please enter your name.")
    d2 = _FakeDialog("alert", "Hello!")
    d3 = _FakeDialog("confirm", "Continue?")
    d4 = _FakeDialog("prompt", "Looping prompt")

    await ctrl.handle(d1)
    await ctrl.handle(d2)
    await ctrl.handle(d3)
    await ctrl.handle(d4)

    assert d1.accepted_with == "ResolveQ Test User"
    assert d1.dismissed is False
    assert d2.accepted_with is True
    assert d3.accepted_with is True
    assert d4.dismissed is True
    assert ctrl.limit_hit is True
    assert any(k == "dialog_handled" for k, _ in obs)
    assert any(k == "automation_dialog_limit" for k, _ in obs)


def test_browser_regression_coverage_rejects_homepage_only():
    tests = [
        {"test_id": "HOME-001", "type": "ui", "definition": {}},
        {"test_id": "NAV-001", "type": "ui", "definition": {}},
    ]
    # When NAV-001 is the failing repro test, HOME-001 alone MUST NOT satisfy regression coverage!
    indep, missing = compute_browser_regression_coverage(
        tests, ["NAV-001"], {"HOME-001": {"status": "PASS"}, "NAV-001": {"status": "PASS"}}
    )
    assert indep == 0
    assert missing and "HOME-001" in missing[0]

    # Adding an independent non-homepage passing check satisfies coverage!
    tests.append({"test_id": "NAV-002", "type": "ui", "definition": {}})
    indep2, missing2 = compute_browser_regression_coverage(
        tests,
        ["NAV-001"],
        {"HOME-001": {"status": "PASS"}, "NAV-001": {"status": "PASS"}, "NAV-002": {"status": "PASS"}},
    )
    assert indep2 == 1
    assert missing2 == []


def test_browser_suite_digest_detects_definition_mutation():
    suite_a = [{"test_id": "NAV-001", "type": "ui", "definition": {"steps": [{"action": "goto", "target": "/about"}]}}]
    suite_b = [{"test_id": "NAV-001", "type": "ui", "definition": {"steps": [{"action": "goto", "target": "/other"}]}}]
    assert compute_browser_suite_digest(suite_a) != compute_browser_suite_digest(suite_b)


def test_nav_test_generator_asserts_http_200_for_broken_internal_links():
    am = ApplicationMap(
        run_id="r1",
        session_id="s1",
        base_url="http://127.0.0.1:8080",
        limits=DiscoveryLimits(),
        pages=[
            PageRecord(url="http://127.0.0.1:8080/", depth=0, status=200, navigation="ok"),
            PageRecord(url="http://127.0.0.1:8080/missing.html", depth=1, status=404, navigation="http_error"),
        ],
    )
    tests = generate_functional_tests(am, has_root_route=True)
    nav = next(t for t in tests if t["test_id"] == "NAV-001")
    assert any(a["assertion"] == "http_status" and a["expected"] == "200" for a in nav["definition"]["expected"])


def test_recovery_status_enum_includes_all_honest_states():
    for state in (
        "NOT_REQUIRED",
        "INSUFFICIENT_EVIDENCE",
        "RECOVERY_UNSUPPORTED",
        "NO_SAFE_CANDIDATE",
        "INSUFFICIENT_REGRESSION_COVERAGE",
        "AWAITING_APPROVAL",
        "ROLLBACK_BLOCKED",
        "ALREADY_AT_TARGET",
        "ROLLBACK_SUCCESSFUL",
    ):
        assert hasattr(RecoveryStatus, state)
