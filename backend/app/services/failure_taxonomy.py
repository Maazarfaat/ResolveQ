"""Canonical ResolveQ failure taxonomy and deterministic classification helpers.

Ensures browser automation failures, navigation timeouts, sandbox isolation blocks,
dependency issues, and unsupported capabilities are NEVER misreported as application defects.
"""
from __future__ import annotations

from typing import Literal

FailureCategory = Literal[
    "APPLICATION_DEFECT",
    "BROWSER_AUTOMATION_ERROR",
    "NAVIGATION_TIMEOUT",
    "SANDBOX_RESTRICTION",
    "EXTERNAL_RESOURCE_UNAVAILABLE",
    "DEPENDENCY_FAILURE",
    "CONFIGURATION_REQUIRED",
    "UNSUPPORTED_CAPABILITY",
    "INSUFFICIENT_EVIDENCE",
    "INCONCLUSIVE",
]

ALL_FAILURE_CATEGORIES: frozenset[str] = frozenset({
    "APPLICATION_DEFECT",
    "BROWSER_AUTOMATION_ERROR",
    "NAVIGATION_TIMEOUT",
    "SANDBOX_RESTRICTION",
    "EXTERNAL_RESOURCE_UNAVAILABLE",
    "DEPENDENCY_FAILURE",
    "CONFIGURATION_REQUIRED",
    "UNSUPPORTED_CAPABILITY",
    "INSUFFICIENT_EVIDENCE",
    "INCONCLUSIVE",
})

AUTOMATION_OR_ENV_CATEGORIES: frozenset[str] = frozenset({
    "BROWSER_AUTOMATION_ERROR",
    "NAVIGATION_TIMEOUT",
    "SANDBOX_RESTRICTION",
    "EXTERNAL_RESOURCE_UNAVAILABLE",
    "DEPENDENCY_FAILURE",
    "CONFIGURATION_REQUIRED",
    "UNSUPPORTED_CAPABILITY",
})


def classify_browser_failure(message: str | None, *, obs_kind: str = "") -> FailureCategory:
    """Deterministically classify a browser/sandbox failure message."""
    msg = (message or "").lower()
    kind = (obs_kind or "").lower()

    if kind in ("external_blocked",) or "err_blocked_by_client" in msg or "blockedbyclient" in msg:
        return "SANDBOX_RESTRICTION"
    if kind in ("dialog_handled",):
        return "INCONCLUSIVE"
    if kind in ("automation_dialog_limit",) or "pydantic" in msg or "validationerror" in msg or "chromium sandboxing failed" in msg:
        return "BROWSER_AUTOMATION_ERROR"
    if "target closed" in msg or "browser disconnected" in msg or "page crashed" in msg:
        return "BROWSER_AUTOMATION_ERROR"
    if "navigation timeout" in msg or ("page.goto" in msg and "timeout" in msg) or "timed out waiting for domcontentloaded" in msg:
        return "NAVIGATION_TIMEOUT"
    if "err_name_not_resolved" in msg or "err_connection_refused" in msg or "err_internet_disconnected" in msg:
        if "127.0.0.1" in msg or "localhost" in msg:
            return "DEPENDENCY_FAILURE"
        return "EXTERNAL_RESOURCE_UNAVAILABLE"
    if "module not found" in msg or "cannot find module" in msg or "modulenotfounderror" in msg or "importerror" in msg:
        return "DEPENDENCY_FAILURE"
    if "missing env" in msg or "api key" in msg or "configuration" in msg:
        return "CONFIGURATION_REQUIRED"
    if kind in ("browser_error", "navigation_error") or "http 404" in msg or "http 500" in msg or "assertion failed" in msg:
        return "APPLICATION_DEFECT"
    if "timeout" in msg:
        return "NAVIGATION_TIMEOUT"
    return "INCONCLUSIVE"


def is_shared_automation_failure(results_by_revision: list[dict]) -> bool:
    """Return True when multiple evaluated revisions all fail due to the same non-app automation/timeout issue."""
    if len(results_by_revision) < 2:
        return False
    categories = [str(r.get("failure_category") or "") for r in results_by_revision]
    return all(c in ("BROWSER_AUTOMATION_ERROR", "NAVIGATION_TIMEOUT") for c in categories) and len(set(categories)) == 1
