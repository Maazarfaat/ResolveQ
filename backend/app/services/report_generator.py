"""ResolveQ Investigation Report Generator — Visual Evidence HTML + JSON (Iteration 2).

Standalone, offline-ready, A4 print/PDF-friendly HTML reports in ResolveQ's warm ivory
design language, backed strictly by deterministic recorded evidence:
- Provenance-aware, SHA-256-verified, deduplicated PNG screenshot embedding
  (never guesses status for ambiguous historical screenshots; privacy-conscious default)
- Genuine Before / Candidate Preview / After Recovery side-by-side visual comparisons
- Evidence-based unique defect grouping (unique defects vs supporting findings)
- Generic visual API & business-logic comparisons (bars, field diffs, plain explanations)
- Safe, bounded side-by-side source code / Git diff comparisons
- Grounded AI explanation auditing (deterministic facts always remain authoritative)
- Separate Initial Investigation vs. Post-Recovery Verification metric panels
- Honest agent timing ("Timing unavailable" when unrecorded instead of fake 0ms)
- Plain-English user-facing terminology with full expandable technical appendix
"""
from __future__ import annotations

import base64
import hashlib
import html
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.config import settings
from app.services.report_insights import (
    build_api_visual_comparisons,
    build_source_code_evidence,
    ground_ai_explanations,
    group_findings_into_defects,
    normalize_route_target,
    resolve_screenshot_provenance,
    separate_investigation_and_recovery_metrics,
)

# Protect URL schemes (http://, https://, ws://, wss://) so "http://127.0.0.1" is never
# mistakenly matched by Windows drive-letter path redaction.
_URL_SCHEME_RE = re.compile(r"(?:https?|wss?)://[^\s\"'`<>]+", re.IGNORECASE)
_ABS_WIN_PATH_RE = re.compile(
    r"(?<![A-Za-z0-9])[A-Za-z]:[\\/](?:[^\\/:*?\"<>|\r\n]+[\\/])*[^\\/:*?\"<>|\r\n,;\"'`)]+(?=\s*(?:$|[\"'`<>,;\r\n):]|(?:\s+(?:in|on|at|with|from|to|for|and|or|is|was|failed|line)\b)))"
)
_ABS_WIN_DRIVE_FALLBACK_RE = re.compile(
    r"(?<![A-Za-z0-9])[A-Za-z]:[\\/][^\r\n\"'`<>;,]*?(?:\.[A-Za-z0-9]{1,10}(?=\b|\s|$)|(?=[\\/]?[\s\"'`<>;,]|$))"
)
_ABS_UNIX_PATH_RE = re.compile(r"/(?:Users|home|root|var|etc|tmp)/(?:[^/\s\"'<>,;\r\n]+/)*[^/\s\"'<>,;\r\n]+")
_SECRET_KV_RE = re.compile(
    r"((?:api[_-]?key|secret|token|password|passwd|authorization|bearer)\s*[:=]\s*['\"]?)([^\s'\",;&]{4,})",
    re.IGNORECASE,
)

_PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
_SAFE_INV_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,80}$")
MAX_SCREENSHOT_BYTES = 4 * 1024 * 1024
MAX_TOTAL_EMBED_BYTES = 16 * 1024 * 1024

_RESOLVEQ_LOGO_SVG = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64" width="38" height="38" '
    'aria-hidden="true" style="flex-shrink:0;border-radius:10px;">'
    '<rect width="64" height="64" rx="18" fill="#272c25"/>'
    '<path d="M21 33a11 11 0 1 1 3.3 7.9" fill="none" stroke="#f5eee2" stroke-width="6" stroke-linecap="round"/>'
    '<path d="m20 26 1 8 8-1" fill="none" stroke="#f5eee2" stroke-width="5" stroke-linecap="round" stroke-linejoin="round"/>'
    '<path d="m28 33 4.5 4.5L43 27" fill="none" stroke="#db744e" stroke-width="6" stroke-linecap="round" stroke-linejoin="round"/>'
    '</svg>'
)

_TEST_LABEL_MAP: dict[str, tuple[str, str]] = {
    "HOME-001": ("Homepage loading test", "Confirms the main page opens cleanly with no runtime errors."),
    "UI-BTN-001": ("Button interaction test", "Checks that interactive buttons respond without JavaScript errors."),
    "UI-CTRL-001": ("Form control input test", "Verifies form inputs accept user data as expected."),
    "UI-PERSIST-001": ("Saved information persistence test", "Confirms browser-stored information survives a page reload."),
    "UI-IMG-001": ("Image interaction test", "Checks that clicking the image responds cleanly and updates its source."),
    "UI-RESP-001": ("Responsive layout test", "Ensures the desktop layout fits the screen without horizontal overflow."),
    "BRW-LOAD-001": ("Initial page load test", "Confirms the target page renders without HTTP or JavaScript errors."),
    "BRW-KBD-001": ("Keyboard interaction test", "Checks that pressing arrow keys produces an observable state change."),
    "BRW-CALC-001": ("Change in numerical value test", "Observes numeric state changes after user interaction."),
    "BRW-RESET-001": ("Reset action test", "Verifies starting a new game resets active state and counters."),
    "BRW-PERSIST-001": ("State persistence test", "Confirms saved browser state survives a full page reload."),
    "BRW-REG-001": ("Responsive layout regression test", "Checks that the desktop viewport displays without horizontal overflow."),
    "health_check": ("Application health check", "Confirms the service responds and reports healthy status."),
    "version_check": ("Running version check", "Verifies the service reports its active build or version."),
    "catalog_db_check": ("Catalog and database read check", "Checks that core read endpoints can query stored records."),
    "diagnostics_log_check": ("Runtime diagnostics check", "Inspects diagnostic status exposed by the running service."),
}

_AGENT_META: list[tuple[str, str, str]] = [
    ("reproduction_agent", "Reproduction Agent", "Attempts to reproduce the reported problem."),
    ("hypothesis_agent", "Hypothesis Agent", "Identifies possible explanations for the behaviour."),
    ("experiment_agent", "Experiment Agent", "Runs diagnostic tests and maps evidence."),
    ("verification_agent", "Verification Agent", "Checks which explanations are supported by evidence."),
    ("recovery_agent", "Recovery Agent", "Evaluates previous revisions when recovery is justified."),
]

_STAGE_LABELS: dict[str, str] = {
    "clone_ms": "Repository Clone",
    "inspect_ms": "Code Inspection",
    "static_ms": "Static Analysis",
    "sandbox_create_ms": "Sandbox Provisioning",
    "install_deps_ms": "Dependency Setup",
    "app_start_ms": "App Startup",
    "readiness_ms": "Readiness Check",
    "browser_discovery_ms": "Browser Discovery",
    "functional_tests_ms": "Functional Tests",
    "cleanup_ms": "Sandbox Cleanup",
    "evidence_finalize_ms": "Evidence Hashing",
}


def _sanitize_text(val: Any) -> str:
    text = str(val or "")
    saved_urls: list[str] = []

    def _stash_url(m: re.Match[str]) -> str:
        idx = len(saved_urls)
        saved_urls.append(m.group(0))
        return f"__RESOLVEQ_URL_{idx}__"

    text = _URL_SCHEME_RE.sub(_stash_url, text)
    text = re.sub(
        r"(?<![A-Za-z0-9])[A-Za-z]:[\\/](?:Users|Program Files(?: \(x86\))?|Windows|Temp)[\\/][^\r\n\"'`<>;,]*?(?:\.[A-Za-z0-9]{1,10}\b|(?=\s{2,}|[\"'`<>;,\r\n]|$))",
        "<local-path-redacted>",
        text,
        flags=re.IGNORECASE,
    )
    text = _ABS_WIN_PATH_RE.sub("<local-path-redacted>", text)
    text = _ABS_WIN_DRIVE_FALLBACK_RE.sub("<local-path-redacted>", text)
    text = _ABS_UNIX_PATH_RE.sub("<local-path-redacted>", text)
    for idx, url in enumerate(saved_urls):
        text = text.replace(f"__RESOLVEQ_URL_{idx}__", url)
    text = _SECRET_KV_RE.sub(r"\1<redacted>", text)
    return text


def _esc(val: Any) -> str:
    return html.escape(_sanitize_text(val), quote=True)


def _fmt_dur(ms: Any, *, allow_unavailable: bool = False) -> str:
    if ms is None:
        return "Timing unavailable" if allow_unavailable else "—"
    try:
        val = float(ms)
    except (TypeError, ValueError):
        return "Timing unavailable" if allow_unavailable else "—"
    if val < 0:
        return "Timing unavailable" if allow_unavailable else "—"
    if val == 0.0 and allow_unavailable:
        return "Timing unavailable"
    if val < 1000:
        return f"{round(val)}ms"
    if val < 60000:
        return f"{val / 1000:.1f}s"
    mins = int(val // 60000)
    secs = round((val % 60000) / 1000)
    return f"{mins}m {secs}s"


def _fmt_date(iso: Any) -> str:
    raw = str(iso or "").strip()
    if not raw:
        return "—"
    try:
        dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.strftime("%Y-%m-%d %H:%M UTC")
    except ValueError:
        return raw[:19]


def _fmt_bytes(num: Any) -> str:
    try:
        n = int(num)
    except (TypeError, ValueError):
        return "—"
    if n < 1024:
        return f"{n} B"
    if n < 1024 * 1024:
        return f"{n / 1024:.1f} KB"
    return f"{n / (1024 * 1024):.2f} MB"


def _badge_style(status: str) -> str:
    s = (status or "").upper()
    if s in (
        "SUPPORTED", "SUPPORTING", "PASS", "PASSED", "FIXED", "STABLE_PASS",
        "ROLLBACK_SUCCESSFUL", "COMPLETED", "RESOLVED", "APPROVED",
        "EXPECTED_BEHAVIOUR", "VERIFIED", "OK", "ELIGIBLE", "RECOVERY_SUCCESSFUL",
    ):
        return "background:#eaf3ea;color:#2e5a33;border-color:#b9d5bb;"
    if s in (
        "REJECTED", "CONTRADICTING", "FAIL", "FAILED", "ASSERTION_FAILED",
        "REGRESSION", "ROLLBACK_BLOCKED", "POST_RECOVERY_FAILED", "CONFIRMED",
        "STILL_FAILING", "TAMPERED", "INVALID", "BLOCKED", "ERROR", "TIMEOUT",
        "ENDPOINT_NOT_FOUND", "CONNECTION_ERROR", "INVALID_RESPONSE", "HTTP_ERROR",
        "NAV_FAILED",
    ) or s.startswith("HTTP 4") or s.startswith("HTTP 5"):
        return "background:#fbece9;color:#9a3420;border-color:#e7beb6;"
    if s in (
        "CONFLICTING", "INCONCLUSIVE", "NEEDS_CLARIFICATION", "AWAITING_APPROVAL",
        "INSUFFICIENT_REGRESSION_COVERAGE", "INSUFFICIENT_INVESTIGATION_COVERAGE",
        "INSUFFICIENT_EVIDENCE", "NO_SAFE_CANDIDATE", "RECOVERY_UNSUPPORTED",
        "HUMAN_INTERVENTION_REQUIRED", "ESCALATED_TO_HUMAN", "DEGRADED",
        "SUSPECTED", "PARTIALLY_VERIFIED", "STATIC_FINDING", "POSSIBLE",
        "SANDBOX_RESTRICTION", "UNSUPPORTED", "NOT_EXECUTED", "SKIPPED",
        "CANCELLED", "MISSING", "UNVERIFIED", "AMBIGUOUS",
    ):
        return "background:#fbf3e3;color:#825a12;border-color:#e6cfa0;"
    return "background:#f1f1eb;color:#4c5242;border-color:#d8dad0;"


def _human_status(status: str) -> str:
    s = (status or "").upper()
    labels = {
        "PASS": "Passed",
        "FAIL": "Failed",
        "ASSERTION_FAILED": "Assertion Failed",
        "ERROR": "Automation Error",
        "AUTOMATION_ERROR": "Automation Error",
        "TIMEOUT": "Timed Out",
        "CANCELLED": "Cancelled",
        "COMPLETED": "Completed",
        "FAILED": "Failed",
        "NOT_REQUIRED": "Not Required",
        "ROLLBACK_SUCCESSFUL": "Recovery Successful",
        "ROLLBACK_BLOCKED": "Recovery blocked because required checks failed",
        "AWAITING_APPROVAL": "Awaiting Human Approval",
        "NO_SAFE_CANDIDATE": "No Safe Candidate",
        "INSUFFICIENT_EVIDENCE": "Insufficient Evidence",
        "INSUFFICIENT_INVESTIGATION_COVERAGE": "Some requirements could not be fully verified",
        "INSUFFICIENT_REGRESSION_COVERAGE": "Insufficient Regression Coverage",
        "HUMAN_INTERVENTION_REQUIRED": "Human Review Required",
        "NEEDS_CLARIFICATION": "Needs Clarification",
        "RECOVERY_UNSUPPORTED": "Recovery Unsupported",
        "SANDBOX_RESTRICTION": "Sandbox Restriction",
        "EXPECTED_BEHAVIOUR": "Expected Behaviour",
        "PARTIALLY_VERIFIED": "Partially Verified",
        "NOT_EXECUTED": "Not Run",
        "UNSUPPORTED": "Unsupported",
        "SKIPPED": "Skipped",
        "FIXED": "Fixed",
        "STABLE_PASS": "Passed",
        "REGRESSION": "New Regression",
        "STILL_FAILING": "Still Failing",
        "SUPPORTED": "Supported",
        "INCONCLUSIVE": "Inconclusive",
        "CONFIRMED": "Confirmed Defect",
        "SUSPECTED": "Suspected",
        "APPROVED": "Approved",
        "REJECTED": "Rejected",
        "POST_RECOVERY_FAILED": "Post-Recovery Failed",
        "ALREADY_AT_TARGET": "Already at Target",
        "OBSERVED": "Observed",
        "UNVERIFIED": "Unverified",
        "HTTP_ERROR": "HTTP Error",
        "NAV_FAILED": "Navigation Failed",
    }
    if s in labels:
        return labels[s]
    if s.startswith("HTTP "):
        return status
    return (status or "Unknown").replace("_", " ").title()


def _human_test_label(test: dict[str, Any]) -> tuple[str, str]:
    pid = str(test.get("probe_id") or "").strip()
    raw_name = str(test.get("name") or "").strip()
    if pid in _TEST_LABEL_MAP:
        return _TEST_LABEL_MAP[pid]
    if pid.startswith("NAV-"):
        return (raw_name or "Internal navigation route test", "Verifies discovered internal pages open without HTTP errors.")
    if pid.startswith("UI-FORM-"):
        return (raw_name or "Form visibility test", "Confirms discovered forms render and remain usable on the page.")
    if pid.startswith("UI-INP-"):
        return (raw_name or "Input field visibility test", "Confirms discovered input fields are visible and accessible.")
    if pid.startswith("UI-BTN-"):
        return (raw_name or "Button interaction test", "Checks that interactive buttons respond without JavaScript errors.")
    if pid.startswith("API-"):
        return (raw_name or "API endpoint check", "Confirms the API endpoint responds quickly with an expected status.")
    if pid.startswith("auto_val_reg_"):
        return (raw_name or "Input validation regression check", "Ensures invalid input continues to be rejected cleanly.")
    if pid.startswith("auto_missing_field_"):
        return (raw_name or "Required field validation check", "Ensures missing required fields are rejected properly.")
    if pid.startswith("repro_"):
        if raw_name and raw_name.lower() != pid.lower():
            return (raw_name, "Checks the specific operation involved in the reported incident.")
        ep = str(test.get("endpoint") or "")
        return (f"Reproduce reported issue on {ep}" if ep else "Incident reproduction check", "Checks the specific operation involved in the reported incident.")
    if raw_name:
        return (raw_name, "Verifies expected runtime behaviour observed during testing.")
    return (pid.replace("_", " ").replace("-", " ").title() or "Functional check", "Checks application behaviour in the sandbox.")


def _human_assertion_summary(test: dict[str, Any]) -> tuple[str, str]:
    details = test.get("assertion_details") or []
    exp_parts: list[str] = []
    act_parts: list[str] = []

    if isinstance(details, list) and details:
        for d in details:
            if not isinstance(d, dict):
                continue
            aname = str(d.get("assertion") or d.get("check") or d.get("field") or "check")
            exp_v = d.get("expected")
            act_v = d.get("actual")
            passed = bool(d.get("passed"))
            err_v = d.get("error")
            if aname == "page_loaded":
                exp_parts.append("Page loads completely")
                act_parts.append(f"Loaded ({act_v})" if passed else f"Did not load ({err_v or act_v})")
            elif aname == "http_status":
                exp_parts.append(f"HTTP {exp_v}")
                act_parts.append(f"HTTP {act_v}")
            elif aname == "no_page_errors":
                exp_parts.append("No uncaught JavaScript errors")
                act_parts.append("0 uncaught errors" if passed else str(act_v or err_v or "JavaScript errors found"))
            elif aname == "storage_key_present":
                exp_parts.append(f"Stored value present ({exp_v})")
                act_parts.append(f"Present: {act_v}" if passed else f"Missing ({act_v})")
            elif aname == "image_src_changed":
                exp_parts.append("Image source changes after click")
                act_parts.append("Image updated after click" if passed else f"No change ({act_v})")
            elif aname == "no_horizontal_overflow":
                exp_parts.append("Fits desktop viewport")
                act_parts.append("Fits viewport cleanly" if passed else "Horizontal overflow detected")
            elif aname == "assert_state_change":
                exp_parts.append("Observable state change")
                act_parts.append("State changed" if passed else f"Unchanged ({act_v})")
            elif aname == "assert_numeric_delta":
                exp_parts.append("Change in numerical value")
                act_parts.append(f"Numerical value changed ({act_v})" if passed else f"Unchanged ({act_v})")
            elif aname == "url_matches":
                exp_parts.append(f"URL matches {exp_v}")
                act_parts.append(str(act_v or ""))
            elif str(d.get("op") or "").lower() == "exists":
                fld = str(d.get("field") or aname)
                exp_parts.append(f"Field '{fld}' is present")
                act_parts.append(f"Field '{fld}' returned" if passed else f"Field '{fld}' missing")
            else:
                act_str = str(act_v)
                if len(act_str) > 90:
                    act_str = act_str[:87] + "…"
                exp_parts.append(f"{aname.replace('_', ' ')}: {exp_v}")
                act_parts.append(f"{aname.replace('_', ' ')}: {act_str}" + (f" ({err_v})" if err_v else ""))

    exp_text = "; ".join(exp_parts) if exp_parts else str(test.get("expected_summary") or "—")
    act_text = "; ".join(act_parts) if act_parts else str(test.get("actual_summary") or "—")

    # Replace raw internal labels in plain-English columns
    exp_text = re.sub(r"provenance=([a-z_]+)", lambda m: "Source: " + m.group(1).replace("_", " "), exp_text)
    exp_text = exp_text.replace("[smoke-only]", "(basic check)")
    if act_text.strip().lower() == "status=pass":
        act_text = "Passed"
    elif act_text.strip().lower() == "status=fail":
        act_text = "Failed"
    return exp_text, act_text


def _is_automation_error(test: dict[str, Any]) -> bool:
    st = str(test.get("status") or "").upper()
    out = str(test.get("outcome") or "").upper()
    return st in ("ERROR", "TIMEOUT", "CANCELLED") or out in ("ERROR", "TIMEOUT", "CANCELLED", "AUTOMATION_ERROR", "CONNECTION_ERROR")


def _is_safe_relative_png(rel_path: str) -> bool:
    if not rel_path or not rel_path.lower().endswith(".png"):
        return False
    if "\x00" in rel_path or "\\" in rel_path:
        return False
    if rel_path.startswith("/") or re.match(r"^[A-Za-z]:", rel_path):
        return False
    parts = rel_path.split("/")
    if any(p in ("", ".", "..") for p in parts):
        return False
    return True


def _extract_verified_screenshots(
    *,
    inv: dict[str, Any],
    evidence_rows: list[dict[str, Any]],
    tests: list[dict[str, Any]],
    candidates: list[dict[str, Any]],
    recovery_results: list[dict[str, Any]],
    include_screenshots: bool,
    evidence_root: Path | None = None,
) -> dict[str, Any]:
    """Safely locate, verify, provenance-tag, deduplicate, and embed genuine PNG screenshots."""
    investigation_id = str(inv.get("id") or "")
    png_rows = [
        ev for ev in evidence_rows
        if str(ev.get("media_type") or "").lower() == "image/png"
        or str(ev.get("rel_path") or "").lower().endswith(".png")
        or "screenshot" in str(ev.get("kind") or "").lower()
    ]

    result: dict[str, Any] = {
        "include_screenshots": include_screenshots,
        "total_references": len(png_rows),
        "embedded_unique": 0,
        "deduplicated_refs": 0,
        "skipped_issues": [],
        "categories": {
            "Application overview": [],
            "Confirmed defects": [],
            "Successful functional tests": [],
            "Automation errors": [],
            "Candidate verification": [],
            "Recovery verification": [],
            "Unclassified historical screenshots": [],
        },
        "all_verified": [],
        "phase_captures": [],
        "by_test_id": {},
        "total_embedded_bytes": 0,
    }
    if not png_rows:
        return result

    if not include_screenshots:
        result["skipped_issues"] = [
            {
                "title": str(ev.get("title") or ev.get("rel_path") or "Screenshot"),
                "evidence_id": str(ev.get("id") or ""),
                "status": "EXCLUDED",
                "reason": "Excluded by privacy-conscious default. Enable screenshot inclusion to embed verified PNG images.",
            }
            for ev in png_rows
        ]
        return result

    if not _SAFE_INV_ID_RE.fullmatch(investigation_id):
        result["skipped_issues"].append({
            "title": "Investigation screenshots",
            "evidence_id": "",
            "status": "BLOCKED",
            "reason": "Invalid investigation identifier; refused to access evidence storage.",
        })
        return result

    root = (evidence_root or Path(settings.evidence_dir)).resolve()
    inv_root = (root / investigation_id).resolve()
    if not inv_root.is_relative_to(root):
        result["skipped_issues"].append({
            "title": "Investigation screenshots",
            "evidence_id": "",
            "status": "BLOCKED",
            "reason": "Resolved evidence directory escaped configured evidence root.",
        })
        return result

    seen_by_sha: dict[str, dict[str, Any]] = {}
    total_bytes = 0

    for ev in png_rows:
        ev_id = str(ev.get("id") or "")
        title = str(ev.get("title") or "Screenshot")
        rel_path = str(ev.get("rel_path") or "")
        expected_sha = str(ev.get("sha256") or "").strip().lower()
        expected_size = ev.get("size_bytes")
        media_type = str(ev.get("media_type") or "").lower()

        def _skip(status: str, reason: str) -> None:
            result["skipped_issues"].append({
                "title": title, "evidence_id": ev_id, "status": status, "reason": reason,
            })

        # 1. Ownership check
        row_inv = ev.get("investigation_id")
        if row_inv is not None and str(row_inv) != investigation_id:
            _skip("BLOCKED", "Screenshot belongs to a different investigation and was blocked.")
            continue

        # 2. Pre-reported integrity check
        integ = ev.get("integrity")
        if isinstance(integ, dict) and integ.get("valid") is False:
            _skip("INVALID", f"Stored evidence integrity failed: {integ.get('reason') or 'checksum mismatch'}.")
            continue

        # 3. PNG-only safe relative path
        if media_type != "image/png" or not _is_safe_relative_png(rel_path):
            _skip("BLOCKED", "Only safe relative PNG evidence files owned by this investigation may be embedded.")
            continue

        if not rel_path.startswith(f"{investigation_id}/"):
            _skip("BLOCKED", "Screenshot path does not reside inside this investigation's evidence folder.")
            continue

        raw_target = root / rel_path
        if raw_target.is_symlink():
            _skip("BLOCKED", "Refused to embed symlinked file.")
            continue

        target = raw_target.resolve()
        if not target.is_relative_to(inv_root) or not target.is_relative_to(root):
            _skip("BLOCKED", "Resolved screenshot path escaped the investigation evidence boundary.")
            continue

        if not target.is_file():
            _skip("MISSING", "Screenshot file is missing from evidence storage.")
            continue

        try:
            file_size = target.stat().st_size
        except OSError:
            _skip("MISSING", "Unable to inspect screenshot file on disk.")
            continue
        if file_size <= 0 or file_size > MAX_SCREENSHOT_BYTES:
            _skip("OVERSIZED", f"Screenshot file size ({_fmt_bytes(file_size)}) exceeds safe embedding limit ({_fmt_bytes(MAX_SCREENSHOT_BYTES)}).")
            continue
        if expected_size is not None and int(expected_size) != file_size:
            _skip("INVALID", f"File size mismatch (recorded {expected_size} B, actual {file_size} B).")
            continue

        try:
            data = target.read_bytes()
        except OSError:
            _skip("MISSING", "Unable to read screenshot bytes from disk.")
            continue
        if not data.startswith(_PNG_MAGIC):
            _skip("INVALID", "File header is not a valid PNG image signature.")
            continue
        actual_sha = hashlib.sha256(data).hexdigest().lower()
        if not expected_sha or actual_sha != expected_sha:
            _skip("INVALID", "SHA-256 checksum verification failed; screenshot was withheld to preserve evidence integrity.")
            continue

        # Honest provenance classification (never guesses!)
        prov = resolve_screenshot_provenance(
            ev, inv=inv, tests=tests, candidates=candidates, recovery_results=recovery_results,
        )
        linked_test = prov["linked_test"]
        cat = prov["category"]
        route = prov["route"]
        http_st = prov["http_status"]

        if prov["is_ambiguous"]:
            card_title = f"Unclassified capture ({prov['test_id'] or route})"
            attempt_desc = f"Historical file {rel_path.rsplit('/', 1)[-1]} stored without complete phase/revision provenance."
            exp_t = "Cannot verify original expected state without reliable execution provenance."
            act_t = "Original image preserved intact, but not assigned to a pass/fail test outcome."
            st_val = "UNVERIFIED"
        elif linked_test:
            label, why = _human_test_label(linked_test)
            exp_t, act_t = _human_assertion_summary(linked_test)
            card_title = label
            attempt_desc = f"{label} ({why})"
            st_val = str(prov["test_status"] or "OBSERVED").upper()
        elif prov["phase"] == "browser_discovery":
            if http_st is not None and int(http_st) >= 400:
                card_title = f"Discovery error page: {route} (HTTP {http_st})"
                attempt_desc = f"Automated browser discovery navigated to {route}."
                exp_t = "Internal link should resolve without HTTP error (e.g. HTTP 200)."
                act_t = f"Server returned HTTP {http_st} on {route}."
                st_val = f"HTTP {http_st}"
            else:
                card_title = f"Discovered page: {route}" if route != "/" else "Discovered homepage (/)"
                attempt_desc = f"Automated browser discovery opened {route} to inspect layout, controls, and network activity."
                exp_t = "Page renders inside the loopback-only sandbox."
                act_t = f"Captured rendered snapshot of {route}" + (f" (HTTP {http_st})." if http_st else ".")
                st_val = "OBSERVED"
        else:
            card_title = title
            attempt_desc = title
            exp_t = "Expected behaviour not recorded for this artifact."
            act_t = "Verified PNG screenshot stored by ResolveQ."
            st_val = str(prov["test_status"] or "VERIFIED")

        ref_entry = {
            "evidence_id": ev_id,
            "title": title,
            "test_id": prov["test_id"],
            "test_label": card_title,
            "status": st_val,
            "phase": prov["phase"],
            "route": route,
            "http_status": http_st,
            "commit_sha": prov["commit_sha"],
            "candidate_id": prov.get("candidate_id"),
            "captured_at": prov["captured_at"],
            "capture_note": prov["capture_note"],
            "is_ambiguous": prov["is_ambiguous"],
            "category": cat,
        }

        # Reuse already-encoded Base64 data URI when image bytes match an earlier verified capture
        # so zero duplicate Base64 inflation occurs while EVERY phase/revision/route provenance stays intact!
        if actual_sha in seen_by_sha:
            group = seen_by_sha[actual_sha]
            shared_uri = group["data_uri"]
            result["phase_captures"].append({
                "phase": prov["phase"],
                "test_id": prov["test_id"],
                "route": route,
                "http_status": http_st,
                "test_result": st_val,
                "commit_sha": prov["commit_sha"],
                "candidate_id": prov.get("candidate_id"),
                "evidence_id": ev_id,
                "captured_at": prov["captured_at"],
                "capture_note": prov["capture_note"],
                "primary_title": card_title,
                "primary_status": st_val,
                "is_ambiguous": prov["is_ambiguous"],
                "sha256": actual_sha,
                "size_bytes": len(data),
                "data_uri": shared_uri,
            })
            group["references"].append(ref_entry)
            result["deduplicated_refs"] += 1
            if prov["test_id"] and not prov["is_ambiguous"]:
                result["by_test_id"][prov["test_id"]] = group["anchor_id"]
            # Upgrade category ONLY when a later reference establishes a stronger specific category,
            # AND keep ALL displayed metadata fields aligned to that winning reference!
            prio = {
                "Confirmed defects": 5,
                "Recovery verification": 4,
                "Candidate verification": 3,
                "Automation errors": 3,
                "Successful functional tests": 2,
                "Application overview": 1,
                "Unclassified historical screenshots": 0,
            }
            if prio.get(cat, 0) > prio.get(group["category"], 0):
                old_cat = group["category"]
                if group in result["categories"][old_cat]:
                    result["categories"][old_cat].remove(group)
                group["category"] = cat
                group["primary_title"] = card_title
                group["primary_status"] = st_val
                group["primary_attempt"] = attempt_desc
                group["primary_expected"] = exp_t
                group["primary_actual"] = act_t
                group["route"] = route
                group["http_status"] = http_st
                group["phase"] = prov["phase"]
                group["commit_sha"] = prov["commit_sha"]
                group["candidate_id"] = prov.get("candidate_id")
                group["captured_at"] = prov["captured_at"]
                group["capture_note"] = prov["capture_note"]
                result["categories"][cat].append(group)
            continue

        if total_bytes + len(data) > MAX_TOTAL_EMBED_BYTES:
            _skip("OVERSIZED", "Total embedded screenshot budget (16 MiB) reached; remaining images omitted.")
            continue

        total_bytes += len(data)
        anchor_id = f"shot-{actual_sha[:12]}"
        b64 = base64.b64encode(data).decode("ascii")
        data_uri = f"data:image/png;base64,{b64}"
        result["phase_captures"].append({
            "phase": prov["phase"],
            "test_id": prov["test_id"],
            "route": route,
            "http_status": http_st,
            "test_result": st_val,
            "commit_sha": prov["commit_sha"],
            "candidate_id": prov.get("candidate_id"),
            "evidence_id": ev_id,
            "captured_at": prov["captured_at"],
            "capture_note": prov["capture_note"],
            "primary_title": card_title,
            "primary_status": st_val,
            "is_ambiguous": prov["is_ambiguous"],
            "sha256": actual_sha,
            "size_bytes": len(data),
            "data_uri": data_uri,
        })
        group = {
            "anchor_id": anchor_id,
            "sha256": actual_sha,
            "size_bytes": len(data),
            "data_uri": data_uri,
            "category": cat,
            "primary_title": card_title,
            "primary_status": st_val,
            "primary_attempt": attempt_desc,
            "primary_expected": exp_t,
            "primary_actual": act_t,
            "route": route,
            "http_status": http_st,
            "phase": prov["phase"],
            "commit_sha": prov["commit_sha"],
            "candidate_id": prov.get("candidate_id"),
            "captured_at": prov["captured_at"],
            "capture_note": prov["capture_note"],
            "is_ambiguous": prov["is_ambiguous"],
            "references": [ref_entry],
        }
        seen_by_sha[actual_sha] = group
        result["categories"].setdefault(cat, []).append(group)
        result["all_verified"].append(group)
        if prov["test_id"] and not prov["is_ambiguous"]:
            result["by_test_id"][prov["test_id"]] = anchor_id

    result["embedded_unique"] = len(seen_by_sha)
    result["total_embedded_bytes"] = total_bytes
    return result


def select_visual_recovery_slots(
    *,
    phase_captures: list[dict[str, Any]],
    current_tests: list[dict[str, Any]],
    defect_groups: list[dict[str, Any]],
    candidates: list[dict[str, Any]],
    recovery_results: list[dict[str, Any]],
    current_commit_sha: str | None = None,
) -> dict[str, Any]:
    """Select genuine Before / Candidate Preview / After Recovery screenshots for the SAME failed test & route.

    Strictly matches test_id, normalized route, execution phase, candidate_id, and revision SHA:
    - NEVER selects an unrelated homepage capture when the failed test targeted another route.
    - NEVER displays a blocked candidate as Candidate Preview.
    - NEVER displays the original faulty revision SHA as After Recovery.
    - Returns None for any slot lacking exact matching verified evidence.
    """
    reliable = [c for c in phase_captures if not c.get("is_ambiguous")]
    if not reliable:
        return {"before": None, "candidate": None, "after": None, "target_test_id": None, "target_route": None}

    restored_rec = next(
        (r for r in recovery_results if str(r.get("status") or "").upper() == "ROLLBACK_SUCCESSFUL"),
        None,
    )
    restored_cand = None
    if restored_rec and restored_rec.get("candidate_id"):
        restored_cand = next((c for c in candidates if c.get("id") == restored_rec["candidate_id"]), None)
    if restored_cand is None:
        restored_cand = next((c for c in candidates if str(c.get("status") or "").upper() == "ROLLBACK_SUCCESSFUL"), None)

    eligible_cand = next((c for c in candidates if c.get("eligible_for_approval")), None)
    target_cand = restored_cand or eligible_cand
    target_cand_id = str(target_cand.get("id") or "") if target_cand else ""
    target_cand_sha = str(
        (restored_rec or {}).get("restored_commit_sha")
        or (target_cand or {}).get("candidate_commit_sha")
        or ""
    )

    # Identify candidate (test_id, normalized_route) targets from failed initial executions
    failed_init = [
        t for t in current_tests
        if str(t.get("status") or "").upper() == "FAIL"
        and not _is_automation_error(t)
    ]
    failed_init.sort(key=lambda t: (
        0 if str(t.get("probe_id") or "").startswith(("NAV-", "repro")) else 1,
        0 if str(t.get("phase") or "") == "reproduction" else 1,
        str(t.get("probe_id") or ""),
    ))

    target_pairs: list[tuple[str | None, str]] = []
    seen_pairs: set[tuple[str | None, str]] = set()
    for t in failed_init:
        pid = str(t.get("probe_id") or "") or None
        rt = normalize_route_target(t.get("endpoint") or "/")
        pair = (pid, rt)
        if pair not in seen_pairs:
            seen_pairs.add(pair)
            target_pairs.append(pair)
    for d in defect_groups:
        rt = normalize_route_target(d.get("route") or "/")
        if not any(p_rt == rt for _, p_rt in target_pairs):
            target_pairs.append((None, rt))
    # Fallback: any reliable failure capture (excluding generic discovery homepage)
    if not target_pairs:
        for cap in reliable:
            if cap.get("phase") in ("functional_tests", "reproduction") and str(cap.get("test_result") or "").upper() in ("FAIL", "ASSERTION_FAILED"):
                pair = (cap.get("test_id"), normalize_route_target(cap.get("route") or "/"))
                if pair not in seen_pairs:
                    seen_pairs.add(pair)
                    target_pairs.append(pair)

    def _sha_matches(cap_sha: str | None, expected_sha: str) -> bool:
        if not expected_sha:
            return True
        if not cap_sha:
            return False
        a = str(cap_sha).lower()
        b = str(expected_sha).lower()
        return a == b or a.startswith(b[:8]) or b.startswith(a[:8])

    chosen_pair: tuple[str | None, str] = target_pairs[0] if target_pairs else (None, "/")
    best_slots: dict[str, Any] = {"before": None, "candidate": None, "after": None, "score": -1}

    for pid, rt in target_pairs:
        # 1. Before Recovery: exact failed test_id + route in reproduction/functional_tests (or HTTP>=400 discovery on same route)
        before_cap = next(
            (
                c for c in reliable
                if c.get("phase") == "reproduction"
                and normalize_route_target(c.get("route")) == rt
                and (pid is None or c.get("test_id") == pid)
                and str(c.get("test_result") or "").upper() in ("FAIL", "ASSERTION_FAILED", "HTTP_ERROR")
                and (not current_commit_sha or _sha_matches(c.get("commit_sha"), current_commit_sha))
            ),
            None,
        ) or next(
            (
                c for c in reliable
                if c.get("phase") == "functional_tests"
                and normalize_route_target(c.get("route")) == rt
                and (pid is None or c.get("test_id") == pid)
                and str(c.get("test_result") or "").upper() in ("FAIL", "ASSERTION_FAILED", "HTTP_ERROR")
                and (not current_commit_sha or _sha_matches(c.get("commit_sha"), current_commit_sha))
            ),
            None,
        ) or next(
            (
                c for c in reliable
                if c.get("phase") == "browser_discovery"
                and normalize_route_target(c.get("route")) == rt
                and c.get("http_status") is not None
                and int(c["http_status"]) >= 400
                and (not current_commit_sha or _sha_matches(c.get("commit_sha"), current_commit_sha))
            ),
            None,
        )

        # 2. Candidate Preview: exact same test_id + route + eligible/restored candidate_id + candidate SHA
        cand_cap = None
        if target_cand_id or target_cand_sha:
            cand_cap = next(
                (
                    c for c in reliable
                    if c.get("phase") == "candidate_verification"
                    and normalize_route_target(c.get("route")) == rt
                    and (pid is None or c.get("test_id") == pid)
                    and (
                        (target_cand_id and str(c.get("candidate_id") or "") == target_cand_id)
                        or (not c.get("candidate_id") and _sha_matches(c.get("commit_sha"), target_cand_sha))
                    )
                    and _sha_matches(c.get("commit_sha"), target_cand_sha)
                ),
                None,
            )

        # 3. After Recovery: exact same test_id + route + restored candidate_id + restored SHA (NEVER original SHA!)
        post_cap = None
        if restored_cand is not None and target_cand_sha:
            post_cap = next(
                (
                    c for c in reliable
                    if c.get("phase") == "post_recovery"
                    and normalize_route_target(c.get("route")) == rt
                    and (pid is None or c.get("test_id") == pid)
                    and (
                        (target_cand_id and str(c.get("candidate_id") or "") == target_cand_id)
                        or (not c.get("candidate_id") and _sha_matches(c.get("commit_sha"), target_cand_sha))
                    )
                    and _sha_matches(c.get("commit_sha"), target_cand_sha)
                    and (not current_commit_sha or not _sha_matches(c.get("commit_sha"), current_commit_sha) or target_cand_sha == current_commit_sha)
                ),
                None,
            )

        score = (2 if before_cap else 0) + (2 if cand_cap else 0) + (3 if post_cap else 0)
        if score > best_slots["score"]:
            chosen_pair = (pid, rt)
            best_slots = {"before": before_cap, "candidate": cand_cap, "after": post_cap, "score": score}

    return {
        "target_test_id": chosen_pair[0],
        "target_route": chosen_pair[1],
        "candidate_id": target_cand_id or None,
        "candidate_tag": (target_cand or {}).get("candidate_tag") or "",
        "candidate_sha": target_cand_sha[:10] if target_cand_sha else "",
        "before": best_slots["before"],
        "candidate": best_slots["candidate"],
        "after": best_slots["after"],
    }


def _svg_donut(segments: list[tuple[int, str, str]], center_top: str, center_sub: str, aria_label: str) -> str:
    total = sum(max(0, v) for v, _, _ in segments)
    r = 38.0
    cx = cy = 50.0
    circ = 2.0 * 3.1415926535 * r
    if total <= 0:
        ring = f'<circle cx="{cx}" cy="{cy}" r="{r}" fill="none" stroke="#e6e6df" stroke-width="11"/>'
    else:
        offset = 0.0
        parts = [f'<circle cx="{cx}" cy="{cy}" r="{r}" fill="none" stroke="#eeefe9" stroke-width="11"/>']
        for val, color, _ in segments:
            if val <= 0:
                continue
            dash = (val / total) * circ
            parts.append(
                f'<circle cx="{cx}" cy="{cy}" r="{r}" fill="none" stroke="{color}" stroke-width="11" '
                f'stroke-dasharray="{dash:.2f} {circ:.2f}" stroke-dashoffset="{-offset:.2f}" '
                f'transform="rotate(-90 {cx} {cy})"/>'
            )
            offset += dash
        ring = "".join(parts)
    legend = "".join(
        f'<div class="chart-leg-row"><span class="chart-dot" style="background:{color}"></span>'
        f'<span>{_esc(lbl)}</span><strong>{val}</strong></div>'
        for val, color, lbl in segments
        if val > 0 or total == 0
    )
    return (
        f'<div class="chart-card avoid-break" role="img" aria-label="{_esc(aria_label)}">'
        f'<svg viewBox="0 0 100 100" width="96" height="96" aria-hidden="true">'
        f'{ring}'
        f'<text x="50" y="48" text-anchor="middle" font-size="16" font-weight="700" fill="#272c25">{_esc(center_top)}</text>'
        f'<text x="50" y="62" text-anchor="middle" font-size="8.5" fill="#606654">{_esc(center_sub)}</text>'
        f'</svg>'
        f'<div class="chart-legend">{legend}</div>'
        f'</div>'
    )


def _svg_bars(items: list[tuple[str, float, str, str]], aria_label: str) -> str:
    if not items:
        return "<p class='small muted'>No timing records available.</p>"
    max_val = max((v for _, v, _, _ in items), default=1.0) or 1.0
    rows = []
    for label, val, val_text, color in items:
        pct = max(2.0, min(100.0, (val / max_val) * 100.0)) if val > 0 else 0.0
        rows.append(
            f'<div class="bar-row">'
            f'<div class="bar-label">{_esc(label)}</div>'
            f'<div class="bar-track"><div class="bar-fill" style="width:{pct:.1f}%;background:{color};"></div></div>'
            f'<div class="bar-val">{_esc(val_text)}</div>'
            f'</div>'
        )
    return f'<div class="bar-chart" role="img" aria-label="{_esc(aria_label)}">{"".join(rows)}</div>'


def _compute_overall_outcome(
    inv: dict[str, Any],
    unique_defect_count: int,
    auto_errors: list[dict[str, Any]],
    failed_tests: list[dict[str, Any]],
    req_cov: dict[str, Any],
    recovery_results: list[dict[str, Any]],
    candidates: list[dict[str, Any]],
) -> tuple[str, str]:
    status = str(inv.get("status") or "").upper()
    rec_status = str(inv.get("recovery_status") or "").upper()
    has_successful_recovery = any(str(r.get("status") or "").upper() == "ROLLBACK_SUCCESSFUL" for r in recovery_results)
    has_eligible = any(bool(c.get("eligible_for_approval")) for c in candidates)

    if has_successful_recovery:
        return ("Recovery Successful", "ROLLBACK_SUCCESSFUL")
    if status == "AWAITING_APPROVAL" or (rec_status == "AWAITING_APPROVAL" and has_eligible):
        return ("Awaiting Human Approval", "AWAITING_APPROVAL")
    if status == "FAILED":
        return ("Investigation Failed", "FAILED")
    if status == "CANCELLED":
        return ("Cancelled", "CANCELLED")
    if status == "NEEDS_CLARIFICATION":
        return ("Needs Clarification", "NEEDS_CLARIFICATION")
    if rec_status == "NO_SAFE_CANDIDATE":
        return ("No Safe Recovery Candidate", "NO_SAFE_CANDIDATE")
    if unique_defect_count > 0 or failed_tests:
        return ("Defects Confirmed", "CONFIRMED")
    if auto_errors:
        return ("Automation Errors Encountered", "ERROR")
    if str(req_cov.get("verdict") or "").upper() == "INSUFFICIENT_INVESTIGATION_COVERAGE":
        return ("Some Requirements Partially Verified", "INSUFFICIENT_INVESTIGATION_COVERAGE")
    if rec_status == "INSUFFICIENT_EVIDENCE":
        return ("Insufficient Evidence", "INSUFFICIENT_EVIDENCE")
    if status == "COMPLETED" and unique_defect_count == 0 and not failed_tests and not auto_errors:
        return ("All Executed Checks Passed", "PASS")
    return (_human_status(status), status)


def _build_plain_summary(
    *,
    inv: dict[str, Any],
    mode: str,
    phase_metrics: dict[str, Any],
    defect_summary: dict[str, Any],
    sandbox_notes: list[dict[str, Any]],
    req_cov: dict[str, Any],
    recovery_results: list[dict[str, Any]],
    candidates: list[dict[str, Any]],
    approvals: list[dict[str, Any]],
    current_tests: list[dict[str, Any]],
    api_comparisons: list[dict[str, Any]],
) -> dict[str, str]:
    init = phase_metrics["initial"]
    n_total = init["total_executions"]
    n_unique = init["unique_checks"]
    n_pass = init["passed_executions"]
    n_fail = init["failed_executions"]
    n_err = init["automation_errors"]
    n_def = defect_summary["unique_defect_count"]
    n_sup = defect_summary["supporting_finding_count"]
    n_sbx = len(sandbox_notes)
    rec_status = str(inv.get("recovery_status") or "").upper()
    inv_status = str(inv.get("status") or "").upper()
    req_total = int(req_cov.get("total_requirements") or 0)
    req_ver = int(req_cov.get("verified_requirements") or req_cov.get("passed") or 0)
    req_part = int(req_cov.get("partially_verified") or 0)
    req_untested = int(req_cov.get("not_executed") or 0)
    req_unsup = int(req_cov.get("unsupported") or 0)
    has_recovery = phase_metrics["has_successful_recovery"]
    has_eligible = any(bool(c.get("eligible_for_approval")) for c in candidates)

    if mode == "repo_analysis":
        what_tested = (
            f"ResolveQ launched the repository in an isolated sandbox and ran {n_total} automated functional check(s) ({n_unique} unique)."
            if n_total > 0
            else "ResolveQ inspected the repository structure in an isolated sandbox, but no automated checks completed."
        )
    else:
        what_tested = (
            f"ResolveQ ran {n_total} automated execution(s) across {n_unique} unique check(s) in an isolated sandbox."
            if n_total > 0
            else "ResolveQ attempted to investigate the reported incident, but no automated checks completed."
        )
        if req_total > 0:
            what_tested += f" {req_total} requirement(s) were tracked for coverage."

    if inv_status == "FAILED":
        what_happened = f"The investigation stopped before completing verification: {inv.get('error_message') or 'execution error recorded'}."
    elif n_total == 0:
        what_happened = inv.get("diagnosis_summary") or "No functional test outcomes were recorded."
    elif n_fail == 0 and n_err == 0:
        what_happened = f"All {n_pass} of {n_total} executed check(s) passed."
        if req_total > 0 and req_ver < req_total:
            what_happened += f" However, only {req_ver} of {req_total} requirement(s) ({req_cov.get('coverage_pct', 0)}%) were fully verified."
    else:
        parts = [f"Initial investigation: {n_pass}/{n_total} execution(s) passed"]
        if n_fail:
            parts.append(f"{n_fail} failed")
        if n_err:
            parts.append(f"{n_err} automation error(s)")
        what_happened = ", ".join(parts) + "."
        if has_recovery:
            rr = next(r for r in recovery_results if str(r.get("status") or "").upper() == "ROLLBACK_SUCCESSFUL")
            what_happened += (
                f" After approval, recovery to {str(rr.get('restored_commit_sha') or '')[:10]} succeeded "
                f"with {rr.get('post_regression_passed')}/{rr.get('post_regression_total')} post-recovery verification checks passing."
            )

    if n_def > 0:
        dlist = defect_summary["unique_defects"]
        titles = "; ".join(d["title"] for d in dlist[:3])
        extra = f" (+{n_def - 3} more)" if n_def > 3 else ""
        sup_note = f" ({n_sup} supporting finding(s) grouped)" if n_sup > n_def else ""
        problems_confirmed = f"{n_def} unique confirmed defect(s){sup_note}: {titles}{extra}."
        biz = next((c for c in api_comparisons if c.get("is_business_logic_mismatch")), None)
        if biz:
            problems_confirmed += f" {biz['plain_explanation']}"
    elif n_fail > 0:
        problems_confirmed = f"{n_fail} failed check execution(s) recorded; inspect failure details below."
    else:
        problems_confirmed = "No functional application defects were confirmed within the tested scope."
    if n_sbx > 0:
        problems_confirmed += f" ({n_sbx} blocked external request(s) are sandbox isolation restrictions, not application defects.)"

    unver_parts = []
    if req_total > 0:
        if req_part:
            unver_parts.append(f"{req_part} requirement(s) partially verified")
        if req_untested:
            unver_parts.append(f"{req_untested} requirement(s) not executed")
        if req_unsup:
            unver_parts.append(f"{req_unsup} requirement(s) unsupported by automated checks")
    if n_err > 0:
        unver_parts.append(f"{n_err} execution(s) stopped by automation errors")
    basic_count = sum(1 for t in current_tests if "smoke-only" in str(t.get("expected_summary") or "").lower())
    if basic_count > 0:
        unver_parts.append(f"{basic_count} basic check(s) confirmed page/control responsiveness without business-specific assertions")
    if inv_status == "NEEDS_CLARIFICATION":
        unver_parts.append("Clarification is required for expected behaviour or target operation")
    remains_unverified = "; ".join(unver_parts) + "." if unver_parts else (
        "No gaps flagged within executed checks; untested edge cases and blocked external services remain outside scope."
    )

    if has_recovery:
        approved_by = approvals[0].get("approver_name") if approvals else None
        action_rec = (
            "Recovery is verified inside the isolated managed deployment"
            + (f" (authorized by {approved_by}). " if approved_by else ". ")
            + "Original source repository remains unchanged; apply this revision separately when ready for production."
        )
    elif has_eligible and rec_status == "AWAITING_APPROVAL":
        action_rec = "A verified recovery candidate awaits explicit human approval. Review the revision comparison and blocked candidates before deciding."
    elif rec_status == "NO_SAFE_CANDIDATE":
        action_rec = "No previous revision passed all safety checks. Fix the issue directly in source code."
    elif n_def > 0:
        action_rec = "Inspect the confirmed defect evidence and evaluate a source-code fix or verified revision recovery."
    elif req_total > 0 and req_ver < req_total:
        action_rec = "Do not treat passed checks as defect-free proof. Add targeted tests or manual verification for partially verified requirements."
    elif n_err > 0 or inv_status == "FAILED":
        action_rec = "Resolve the automation or startup error and re-run verification."
    else:
        action_rec = "No recovery action is required. Retain this report as verified baseline evidence."

    return {
        "what_tested": what_tested,
        "what_happened": what_happened,
        "problems_confirmed": problems_confirmed,
        "remains_unverified": remains_unverified,
        "action_recommended": action_rec,
    }


class InvestigationReportGenerator:
    @classmethod
    def generate_json(cls, bundle: dict[str, Any]) -> dict[str, Any]:
        rec_results = []
        for rr in bundle.get("recovery_results", []):
            copy_rr = dict(rr)
            if copy_rr.get("deploy_path"):
                copy_rr["deploy_path"] = "managed_deploy/" + str(bundle["investigation"].get("repo_slug", "app"))
            rec_results.append(copy_rr)
        clean_bundle = {**bundle, "recovery_results": rec_results}
        return {
            "meta": {
                "tool": "ResolveQ — Verifiable Multi-Agent Code & Incident Resolution",
                "tagline": "Investigate. Verify. Recover.",
                "generated_at": datetime.now(timezone.utc).isoformat(),
                "version": settings.app_version,
                "score_disclaimer": "Heuristic evidence score S / (S + C + 1) is NOT a calibrated probability.",
            },
            **clean_bundle,
        }

    @classmethod
    def generate_html(
        cls,
        report: dict[str, Any],
        *,
        auto_print: bool = False,
        include_screenshots: bool = False,
        evidence_root: Path | None = None,
    ) -> str:
        inv = report["investigation"]
        inv_id = str(inv.get("id") or "")
        mode = str(inv.get("mode") or "report_incident").lower()
        agents = report.get("agents") or []
        hyps = report.get("hypotheses") or []
        conflicts = report.get("conflicts") or []
        candidates = report.get("recovery_candidates") or []
        approvals = report.get("recovery_approvals") or []
        recovery_results = report.get("recovery_results") or []
        evidence = report.get("evidence") or []
        tests = report.get("test_results") or []
        findings = report.get("findings") or []
        audit_events = report.get("audit_events") or []
        matrix = report.get("evidence_matrix") or {}
        timing = report.get("timing_breakdown") or {}
        stage_timings = report.get("stage_timings") or {}
        repo_commits = report.get("repository_commits") or []
        audit = inv.get("verification_audit") or {}
        rs = inv.get("repo_summary") or {}
        bmap = inv.get("browser_map") or {}
        dr = inv.get("discovered_routes") or {}

        e = _esc

        # ── Compute deterministic Iteration 2 insights (safe whether passed in bundle or standalone) ──
        defect_summary = group_findings_into_defects(findings, commit_sha=inv.get("current_commit_sha"))
        api_comparisons = build_api_visual_comparisons(
            test_results=tests, candidates=candidates, recovery_results=recovery_results,
        )
        source_evidence = build_source_code_evidence(
            inv=inv,
            defect_groups=defect_summary["unique_defects"],
            candidates=candidates,
            recovery_results=recovery_results,
        )
        req_cov = audit.get("requirement_coverage") or {}
        req_items = audit.get("requirements") or []
        ai_grounding = ground_ai_explanations(
            inv=inv,
            agents=agents,
            hypotheses=hyps,
            defect_groups=defect_summary["unique_defects"],
            api_comparisons=api_comparisons,
            req_cov=req_cov,
            recovery_results=recovery_results,
        )
        phase_metrics = separate_investigation_and_recovery_metrics(
            inv=inv,
            tests=tests,
            defect_summary=defect_summary,
            evidence=evidence,
            recovery_results=recovery_results,
            approvals=approvals,
        )

        # ── Classify tests ──
        unique_test_ids = {str(t.get("probe_id") or t.get("name") or "") for t in tests if (t.get("probe_id") or t.get("name"))}
        current_rev_tests = [t for t in tests if t.get("phase") not in ("candidate_verification", "post_recovery")]
        cand_exec_tests = [t for t in tests if t.get("phase") == "candidate_verification"]
        post_exec_tests = [t for t in tests if t.get("phase") == "post_recovery"]

        passed_tests = [t for t in current_rev_tests if str(t.get("status") or "").upper() == "PASS"]
        auto_errors = [t for t in current_rev_tests if _is_automation_error(t)]
        failed_tests = [t for t in current_rev_tests if str(t.get("status") or "").upper() != "PASS" and not _is_automation_error(t)]

        suspected_findings = [f for f in findings if str(f.get("verification_status") or "").upper() in ("SUSPECTED", "STATIC_FINDING", "POSSIBLE", "INCONCLUSIVE")]
        sandbox_notes = [f for f in findings if str(f.get("verification_status") or "").upper() == "SANDBOX_RESTRICTION"]
        expected_findings = [f for f in findings if str(f.get("verification_status") or "").upper() == "EXPECTED_BEHAVIOUR"]

        req_total = int(req_cov.get("total_requirements") or len(req_items) or 0)
        req_verified = int(req_cov.get("verified_requirements") or req_cov.get("passed") or 0)
        req_pct = float(req_cov.get("coverage_pct") or 0.0) if req_total > 0 else None

        valid_ev = sum(1 for ev in evidence if (ev.get("integrity") or {}).get("valid"))
        ev_total = len(evidence)
        ev_pct = (valid_ev / ev_total * 100.0) if ev_total > 0 else None
        test_pass_pct = (len(passed_tests) / len(current_rev_tests) * 100.0) if current_rev_tests else None

        # ── Safe, provenance-verified screenshots ──
        shot_data = _extract_verified_screenshots(
            inv=inv,
            evidence_rows=evidence,
            tests=tests,
            candidates=candidates,
            recovery_results=recovery_results,
            include_screenshots=include_screenshots,
            evidence_root=evidence_root,
        )

        # ── Outcome & plain-English summary ──
        outcome_label, outcome_badge = _compute_overall_outcome(
            inv, defect_summary["unique_defect_count"], auto_errors, failed_tests, req_cov, recovery_results, candidates,
        )
        plain = _build_plain_summary(
            inv=inv,
            mode=mode,
            phase_metrics=phase_metrics,
            defect_summary=defect_summary,
            sandbox_notes=sandbox_notes,
            req_cov=req_cov,
            recovery_results=recovery_results,
            candidates=candidates,
            approvals=approvals,
            current_tests=current_rev_tests,
            api_comparisons=api_comparisons,
        )
        is_clean_mode_a = (
            mode == "repo_analysis"
            and len(current_rev_tests) > 0
            and len(failed_tests) == 0
            and len(auto_errors) == 0
            and defect_summary["unique_defect_count"] == 0
        )

        active_dur = timing.get("active_duration_ms")
        if active_dur is None and stage_timings.get("total_ms"):
            active_dur = stage_timings["total_ms"]

        # ── Separated Initial Investigation vs Post-Recovery Verification Banner ──
        phase_panel_html = ""
        if phase_metrics["post_recovery"] is not None:
            init_m = phase_metrics["initial"]
            post_m = phase_metrics["post_recovery"]
            banner_cls = "callout-good" if post_m["is_successful"] else "callout-bad"
            phase_panel_html = f"""
            <section id="phases">
              <h2>Initial Investigation vs. Post-Recovery Verification</h2>
              <div class="callout {banner_cls} avoid-break">
                <strong>{'Verified Recovery Completed' if post_m['is_successful'] else 'Post-Recovery Verification Failed'}</strong>
                <p class="small">These represent two separate execution phases with different denominators — they are never merged into a single percentage. Original source repository remains unchanged.</p>
              </div>
              <div class="phase-grid">
                <div class="card avoid-break" style="border-top:3px solid #9a3420;">
                  <div class="row-top"><h3 class="sub-h" style="margin:0;">Phase 1 · Initial Investigation</h3><span class="badge" style="{_badge_style('FAIL' if init_m['failed_executions'] else 'PASS')}">Before recovery</span></div>
                  <dl class="meta-dl">
                    <dt>Original revision</dt><dd><code>{e(str(init_m['commit_sha'] or '')[:10] or '—')}</code></dd>
                    <dt>Unique checks</dt><dd><strong>{init_m['unique_checks']}</strong></dd>
                    <dt>Executions</dt><dd><strong>{init_m['passed_executions']}/{init_m['total_executions']}</strong> passed ({init_m['failed_executions']} failed)</dd>
                    <dt>Unique defects</dt><dd><strong>{init_m['unique_confirmed_defects']}</strong> ({init_m['supporting_findings']} supporting finding(s))</dd>
                    <dt>Reproduction</dt><dd>{'Yes' if init_m['reproduced'] else 'No'} ({init_m['reproduction_failures']}/{init_m['reproduction_attempts']} attempts)</dd>
                  </dl>
                </div>
                <div class="card avoid-break" style="border-top:3px solid {'#2e5a33' if post_m['is_successful'] else '#9a3420'};">
                  <div class="row-top"><h3 class="sub-h" style="margin:0;">Phase 2 · Post-Recovery Verification</h3><span class="badge" style="{_badge_style(str(post_m['status'] or ''))}">{e(_human_status(str(post_m['status'] or '')))}</span></div>
                  <dl class="meta-dl">
                    <dt>Restored revision</dt><dd><code>{e(str(post_m['restored_commit_sha'] or '')[:10] or '—')}</code></dd>
                    <dt>Health check</dt><dd><strong>{'Healthy' if post_m['health_ok'] else 'Failed'}</strong></dd>
                    <dt>Incident replay</dt><dd><strong>{'Fixed' if post_m['repro_fixed'] else 'Still failing'}</strong></dd>
                    <dt>Verification checks</dt><dd><strong>{post_m['checks_passed']}/{post_m['checks_total']}</strong> passed</dd>
                    <dt>Evidence integrity</dt><dd><strong>{post_m['evidence_valid']}/{post_m['evidence_total']}</strong> SHA-256 valid</dd>
                    <dt>Human approval</dt><dd><strong>{e(_human_status(str(post_m['approval_status'])))}</strong>{f" ({e(post_m['approver_name'])})" if post_m.get('approver_name') else ""}</dd>
                  </dl>
                </div>
              </div>
            </section>
            """

        # ── Visual Metric Cards (separating unique defects vs supporting findings!) ──
        req_card_val = f"{req_verified}/{req_total} ({req_pct:.0f}%)" if req_total > 0 and req_pct is not None else "N/A"
        req_card_sub = (
            f"{req_cov.get('partially_verified', 0)} partial · {req_cov.get('not_executed', 0)} untested"
            if req_total > 0 else "No formal requirements"
        )
        init_m = phase_metrics["initial"]
        metrics_html = f"""
        <div class="kpi-grid">
          <div class="kpi-card">
            <div class="kpi-label">Unique Checks</div>
            <div class="kpi-value">{init_m['unique_checks']}</div>
            <div class="kpi-sub">{init_m['total_executions']} total execution(s)</div>
          </div>
          <div class="kpi-card kpi-good">
            <div class="kpi-label">Executions Passed</div>
            <div class="kpi-value">{init_m['passed_executions']}/{init_m['total_executions']}</div>
            <div class="kpi-sub">{f'{test_pass_pct:.0f}% of initial runs' if test_pass_pct is not None else 'No runs'}</div>
          </div>
          <div class="kpi-card {'kpi-bad' if init_m['unique_confirmed_defects'] else ''}">
            <div class="kpi-label">Unique Defects</div>
            <div class="kpi-value">{init_m['unique_confirmed_defects']}</div>
            <div class="kpi-sub">{init_m['supporting_findings']} supporting finding(s)</div>
          </div>
          <div class="kpi-card {'kpi-warn' if init_m['automation_errors'] else ''}">
            <div class="kpi-label">Automation Errors</div>
            <div class="kpi-value">{init_m['automation_errors']}</div>
            <div class="kpi-sub">{init_m['failed_unique_checks']} failed unique check(s)</div>
          </div>
          <div class="kpi-card {'kpi-warn' if (req_total > 0 and req_verified < req_total) else ''}">
            <div class="kpi-label">Requirements Verified</div>
            <div class="kpi-value">{e(req_card_val)}</div>
            <div class="kpi-sub">{e(req_card_sub)}</div>
          </div>
          <div class="kpi-card {'kpi-bad' if (ev_total > 0 and valid_ev < ev_total) else 'kpi-good' if ev_total > 0 else ''}">
            <div class="kpi-label">Evidence Integrity</div>
            <div class="kpi-value">{valid_ev}/{ev_total}</div>
            <div class="kpi-sub">{f'{ev_pct:.0f}% SHA-256 valid' if ev_pct is not None else 'No artifacts'}</div>
          </div>
          <div class="kpi-card">
            <div class="kpi-label">Active Duration</div>
            <div class="kpi-value">{_fmt_dur(active_dur)}</div>
            <div class="kpi-sub">Excludes human wait</div>
          </div>
          <div class="kpi-card">
            <div class="kpi-label">Recovery Outcome</div>
            <div class="kpi-value" style="font-size:13px;line-height:1.3;">{e(_human_status(str(inv.get('recovery_status') or 'NOT_REQUIRED')))}</div>
            <div class="kpi-sub">{len(candidates)} candidate(s) evaluated</div>
          </div>
        </div>
        """

        # ── Inline SVG Charts ──
        test_donut = _svg_donut(
            [
                (len(passed_tests), "#2e5a33", "Passed"),
                (len(failed_tests), "#9a3420", "Failed"),
                (len(auto_errors), "#b7791f", "Automation error"),
            ],
            f"{test_pass_pct:.0f}%" if test_pass_pct is not None else "—",
            "Test pass",
            "Test pass and failure distribution chart",
        )
        req_donut = (
            _svg_donut(
                [
                    (req_verified, "#2e5a33", "Fully verified"),
                    (int(req_cov.get("partially_verified") or 0), "#b7791f", "Partially verified"),
                    (int(req_cov.get("failed") or 0), "#9a3420", "Failed"),
                    (int(req_cov.get("not_executed") or 0) + int(req_cov.get("unsupported") or 0) + int(req_cov.get("inconclusive") or 0), "#8a8f80", "Unverified"),
                ],
                f"{req_pct:.0f}%" if req_pct is not None else "—",
                "Req. coverage",
                "Requirement coverage breakdown chart",
            )
            if req_total > 0
            else (
                '<div class="chart-card avoid-break"><div class="chart-empty"><strong>Requirement Coverage</strong>'
                '<p class="small muted">No formal requirement list was extracted for this run.</p></div></div>'
            )
        )
        ev_donut = _svg_donut(
            [
                (valid_ev, "#2e5a33", "Verified SHA-256"),
                (max(0, ev_total - valid_ev), "#9a3420", "Invalid / missing"),
            ],
            f"{ev_pct:.0f}%" if ev_pct is not None else "—",
            "Integrity",
            "Evidence SHA-256 integrity chart",
        )

        timing_items: list[tuple[str, float, str, str]] = []
        if isinstance(stage_timings, dict) and any(k in stage_timings for k in _STAGE_LABELS):
            for key, lbl in _STAGE_LABELS.items():
                val = stage_timings.get(key)
                if val is not None and float(val) > 0:
                    color = "#ac4c2a" if key in ("functional_tests_ms", "browser_discovery_ms") else "#55644c"
                    timing_items.append((lbl, float(val), _fmt_dur(val), color))
            timing_title = "Execution Stage Timings"
        else:
            for a in agents:
                dur = float(a.get("duration_ms") or 0)
                if dur > 0:
                    lbl = str(a.get("agent_name") or "").replace("_", " ").title()
                    color = "#ac4c2a" if a.get("used_real_llm") else "#55644c"
                    timing_items.append((lbl, dur, _fmt_dur(dur), color))
            if not timing_items and timing.get("active_duration_ms"):
                timing_items.append(("Active Execution", float(timing["active_duration_ms"]), _fmt_dur(timing["active_duration_ms"]), "#55644c"))
            if timing.get("ai_inference_duration_ms"):
                timing_items.append(("AI Inference (subset)", float(timing["ai_inference_duration_ms"]), _fmt_dur(timing["ai_inference_duration_ms"]), "#ac4c2a"))
            if timing.get("recovery_verify_duration_ms"):
                timing_items.append(("Recovery Verification", float(timing["recovery_verify_duration_ms"]), _fmt_dur(timing["recovery_verify_duration_ms"]), "#2e5a33"))
            timing_title = "Recorded Agent & Phase Timings"

        rec_chart_html = ""
        if candidates:
            rec_items = [
                (
                    f"{c.get('candidate_tag') or c.get('candidate_short_sha', '')} ({c.get('candidate_short_sha', '')[:7]})",
                    float(c.get("regression_passed") or 0),
                    f"{c.get('regression_passed', 0)}/{c.get('regression_total', 0)} passed",
                    "#2e5a33" if c.get("status") == "ROLLBACK_SUCCESSFUL" else "#825a12" if c.get("eligible_for_approval") else "#9a3420",
                )
                for c in candidates
            ]
            rec_chart_html = f'<div class="card avoid-break"><h3 class="sub-h">Candidate Regression Comparison</h3>{_svg_bars(rec_items, "Candidate regression pass counts")}</div>'

        charts_html = f"""
        <div class="charts-grid">
          <div class="chart-wrap"><div class="chart-title">Test Pass %</div>{test_donut}</div>
          <div class="chart-wrap"><div class="chart-title">Requirement Coverage %</div>{req_donut}</div>
          <div class="chart-wrap"><div class="chart-title">Evidence Integrity %</div>{ev_donut}</div>
        </div>
        <p class="small muted metric-distinction"><strong>Important distinction:</strong>
          <em>Test Pass %</em> (executed checks that passed), <em>Requirement Coverage %</em> (requirements fully verified),
          and <em>Evidence Integrity %</em> (stored artifacts matching SHA-256 checksums) measure different facts and are never interchangeable.</p>
        <div class="card avoid-break"><h3 class="sub-h">{e(timing_title)}</h3>{_svg_bars(timing_items, timing_title)}</div>
        {rec_chart_html}
        """

        # ── Visual Before / Candidate / After Screenshots Panel (STRICT same failed test/route/phase/candidate/SHA!) ──
        visual_recovery_strip = ""
        if include_screenshots and (candidates or recovery_results):
            vrec = select_visual_recovery_slots(
                phase_captures=shot_data.get("phase_captures") or [],
                current_tests=current_rev_tests,
                defect_groups=defect_summary["unique_defects"],
                candidates=candidates,
                recovery_results=recovery_results,
                current_commit_sha=inv.get("current_commit_sha"),
            )
            before_err_shot = vrec["before"]
            cand_shot = vrec["candidate"]
            post_shot = vrec["after"]
            if before_err_shot or cand_shot or post_shot:
                target_desc = (
                    f"Matched strictly on <code>{e(vrec['target_test_id'] or 'route')}</code> · <code>{e(vrec['target_route'] or '/')}</code>"
                    + (f" · candidate <code>{e(vrec['candidate_sha'])}</code> {e(vrec['candidate_tag'])}" if vrec.get("candidate_sha") else "")
                )

                def _mini_slot(heading: str, badge_txt: str, badge_key: str, shot: dict[str, Any] | None, empty_msg: str) -> str:
                    if shot is None:
                        return (
                            f"<div class='vrec-slot avoid-break'><div class='row-top'><strong>{e(heading)}</strong>"
                            f"<span class='badge' style='{_badge_style('MISSING')}'>Unavailable</span></div>"
                            f"<p class='small muted'>{e(empty_msg)}</p></div>"
                        )
                    http_txt = f" · HTTP {shot['http_status']}" if shot.get("http_status") is not None else ""
                    tid_txt = f" · <code>{e(shot['test_id'])}</code>" if shot.get("test_id") else ""
                    return (
                        f"<div class='vrec-slot avoid-break'>"
                        f"<div class='row-top'><strong>{e(heading)}</strong><span class='badge' style='{_badge_style(badge_key)}'>{e(badge_txt)}</span></div>"
                        f"<button type='button' class='shot-zoom-btn' data-shot-title='{e(heading + ' — ' + shot['primary_title'])}' data-shot-meta='{e(shot['capture_note'])}'>"
                        f"<img src='{shot['data_uri']}' alt='{e(heading)}' loading='lazy'/><span class='shot-zoom-pill no-print'>Expand</span></button>"
                        f"<div class='small muted' style='margin-top:6px;'>Route: <code>{e(shot['route'])}</code>{tid_txt}{e(http_txt)} · Rev: <code>{e(str(shot['commit_sha'] or '—')[:10])}</code></div>"
                        f"<div class='small muted'>{e(shot['capture_note'])}</div></div>"
                    )

                visual_recovery_strip = (
                    "<div class='card avoid-break'><h3 class='sub-h'>Visual Recovery Comparison (Genuine Stored Captures Only)</h3>"
                    f"<p class='small muted' style='margin-bottom:10px;'>{target_desc}. Unrelated homepage screenshots and blocked candidates are never substituted.</p>"
                    "<div class='vrec-grid'>"
                    + _mini_slot("Before Recovery", str((before_err_shot or {}).get("primary_status") or "Error"), "FAIL", before_err_shot, "No verified initial failure screenshot matched this test and route.")
                    + _mini_slot("Candidate Preview (Not Deployed)", str((cand_shot or {}).get("primary_status") or "Preview"), "AWAITING_APPROVAL", cand_shot, "No matching candidate-phase screenshot captured for the eligible/restored revision.")
                    + _mini_slot("After Recovery", str((post_shot or {}).get("primary_status") or "Restored"), "ROLLBACK_SUCCESSFUL", post_shot, "No matching post-recovery screenshot captured for the restored revision.")
                    + "</div></div>"
                )

        # ── Visual Evidence Screenshot Gallery ──
        if shot_data["total_references"] == 0:
            screenshot_section = (
                "<section id='screenshots'><h2>Visual Evidence Screenshots</h2>"
                "<div class='card muted small'>No browser screenshots were recorded for this investigation "
                "(API-only investigations display structured HTTP evidence comparisons below).</div></section>"
            )
        elif not include_screenshots:
            screenshot_section = (
                "<section id='screenshots'><h2>Visual Evidence Screenshots</h2>"
                "<div class='callout callout-info avoid-break'>"
                f"<strong>{shot_data['total_references']} verified screenshot reference(s) available — excluded by privacy-conscious default.</strong>"
                "<p class='small'>Re-export with <code>include_screenshots=true</code> (or enable <em>Include screenshots</em> in ResolveQ) to embed SHA-256-verified offline images.</p>"
                "</div></section>"
            )
        else:
            cat_blocks: list[str] = []
            ordered_cats = [
                "Confirmed defects",
                "Recovery verification",
                "Candidate verification",
                "Application overview",
                "Successful functional tests",
                "Automation errors",
                "Unclassified historical screenshots",
            ]
            for cat_name in ordered_cats:
                items = shot_data["categories"].get(cat_name) or []
                if not items:
                    continue
                cat_note = ""
                if cat_name == "Unclassified historical screenshots":
                    cat_note = (
                        "<p class='small muted' style='margin-bottom:8px;'>These legacy captures lack complete revision/phase provenance "
                        "(or shared filename paths with recovery runs). Original bytes are preserved intact, without guessing a pass/fail label.</p>"
                    )
                cards_html = ""
                for g in items:
                    refs = g["references"]
                    shared_note = ""
                    if len(refs) > 1:
                        ref_tags = " · ".join(
                            f"<code>{e(r['test_id'] or r['route'] or r['phase'])}</code> {e(r['test_label'])}"
                            for r in refs
                        )
                        shared_note = (
                            f"<div class='dedup-note'><strong>Identical image bytes shared by {len(refs)} context(s) "
                            f"(deduplicated via SHA-256):</strong> {ref_tags}</div>"
                        )
                    ev_ids_display = ", ".join(f"<code>{e((r['evidence_id'] or '')[:8])}</code>" for r in refs)
                    rev_line = f" · Rev: <code>{e(str(g['commit_sha'])[:8])}</code>" if g.get("commit_sha") else ""
                    http_line = f" · HTTP {g['http_status']}" if g.get("http_status") is not None else ""
                    cards_html += f"""
                    <article class="shot-card avoid-break" id="{e(g['anchor_id'])}">
                      <div class="shot-img-wrap">
                        <button type="button" class="shot-zoom-btn" data-shot-title="{e(g['primary_title'])}" data-shot-meta="{e(g['capture_note'])}" aria-label="Expand screenshot: {e(g['primary_title'])}">
                          <img src="{g['data_uri']}" alt="Screenshot for {e(g['primary_title'])}" loading="lazy" />
                          <span class="shot-zoom-pill no-print">Expand</span>
                        </button>
                      </div>
                      <div class="shot-body">
                        <div class="row-top">
                          <h3>{e(g['primary_title'])}</h3>
                          <span class="badge" style="{_badge_style(g['primary_status'])}">{e(_human_status(g['primary_status']))}</span>
                        </div>
                        <p class="small muted">Route: <code>{e(g['route'])}</code>{e(http_line)}{rev_line} · Evidence: {ev_ids_display} · {_fmt_bytes(g['size_bytes'])}</p>
                        <dl class="shot-dl">
                          <dt>Attempted</dt><dd>{e(g['primary_attempt'])}</dd>
                          <dt>Expected</dt><dd>{e(g['primary_expected'])}</dd>
                          <dt>Observed</dt><dd>{e(g['primary_actual'])}</dd>
                        </dl>
                        <p class="shot-capture-note">{e(g['capture_note'])}</p>
                        {shared_note}
                      </div>
                    </article>
                    """
                cat_blocks.append(f"<h3 class='cat-h'>{e(cat_name)} ({len(items)})</h3>{cat_note}<div class='shot-grid'>{cards_html}</div>")

            skipped_html = ""
            if shot_data["skipped_issues"]:
                rows_sk = "".join(
                    f"<tr><td>{e(s['title'])}</td><td><code>{e((s['evidence_id'] or '')[:8] or '—')}</code></td>"
                    f"<td><span class='badge' style='{_badge_style(s['status'])}'>{e(s['status'])}</span></td>"
                    f"<td>{e(s['reason'])}</td></tr>"
                    for s in shot_data["skipped_issues"]
                )
                skipped_html = (
                    f"<div class='callout callout-warn avoid-break'>"
                    f"<strong>Unavailable or unverified screenshot(s) ({len(shot_data['skipped_issues'])})</strong>"
                    f"<table><thead><tr><th>Artifact</th><th>ID</th><th>Status</th><th>Reason</th></tr></thead><tbody>{rows_sk}</tbody></table></div>"
                )
            dedup_summary = (
                f" ({shot_data['deduplicated_refs']} duplicate reference(s) deduplicated while preserving contexts)"
                if shot_data["deduplicated_refs"] > 0 else ""
            )
            screenshot_section = (
                f"<section id='screenshots'><h2>Visual Evidence Screenshots</h2>"
                f"{visual_recovery_strip}"
                f"<p class='small muted' style='margin-bottom:12px;'>"
                f"Embedded {shot_data['embedded_unique']} unique SHA-256-verified PNG screenshot(s) "
                f"from {shot_data['total_references']} stored reference(s){dedup_summary} "
                f"({_fmt_bytes(shot_data['total_embedded_bytes'])} raw PNG, offline Base64).</p>"
                f"{''.join(cat_blocks) or '<p class=\"muted small\">No screenshots passed verification checks for embedding.</p>'}"
                f"{skipped_html}</section>"
            )

        # ── Generic Visual API & Business-Logic Comparison Section ──
        api_visual_html = ""
        if api_comparisons:
            ac_cards = ""
            for comp in api_comparisons[:4]:
                field_rows = ""
                for fl in comp["fields"]:
                    if fl["expected"] is None and not fl["mismatch"]:
                        continue
                    row_cls = "diff-bad" if (fl["mismatch"] and not fl["corrected"]) else ("diff-row" if fl["mismatch"] else "")
                    field_rows += (
                        f"<tr class='{row_cls}'>"
                        f"<td><code>{e(fl['field'])}</code></td>"
                        f"<td>{e(fl['expected'] if fl['expected'] is not None else '—')}</td>"
                        f"<td class='{'val-bad' if fl['mismatch'] else ''}'><strong>{e(fl['actual'] if fl['actual'] is not None else '—')}</strong></td>"
                        f"<td>{e(fl['candidate'] if fl['candidate'] is not None else '—')}</td>"
                        f"<td class='{'val-good' if fl['corrected'] else ''}'><strong>{e(fl['restored'] if fl['restored'] is not None else '—')}</strong></td>"
                        f"</tr>"
                    )
                bars_html = ""
                for nb in comp["numeric_bars"][:4]:
                    bar_items = []
                    if nb["expected"] is not None:
                        bar_items.append(("Expected", float(nb["expected"]), str(nb["expected"]), "#55644c"))
                    if nb["actual"] is not None:
                        bar_items.append(("Actual (faulty)", float(nb["actual"]), str(nb["actual"]), "#9a3420"))
                    if nb["restored"] is not None:
                        lbl_r = "Verified restored" if nb["is_restored_verified"] else "Candidate preview"
                        bar_items.append((lbl_r, float(nb["restored"]), str(nb["restored"]), "#2e5a33"))
                    bars_html += f"<div style='margin-top:10px;'><div class='small' style='font-weight:700;margin-bottom:4px;'>{e(nb['label'])}</div>{_svg_bars(bar_items, nb['label'])}</div>"

                ac_cards += f"""
                <div class="card avoid-break">
                  <div class="row-top">
                    <div>
                      <h3 style="margin:0;">{e(comp['name'])}</h3>
                      <div class="small muted"><code>{e(comp['method'])} {e(comp['endpoint'])}</code> · HTTP {e(comp['before_http'] or '—')}</div>
                    </div>
                    <span class="badge" style="{_badge_style('ROLLBACK_SUCCESSFUL' if comp['post_status'] == 'PASS' else comp['before_status'] or '')}">
                      {e('Restored & Verified' if comp['post_status'] == 'PASS' else _human_status(str(comp['before_status'] or '')))}
                    </span>
                  </div>
                  <p class="small" style="margin:6px 0 8px;">{e(comp['plain_explanation'])}</p>
                  {bars_html}
                  {f"<div class='table-scroll' style='margin-top:10px;'><table><thead><tr><th>Field</th><th>Expected</th><th>Actual (Faulty)</th><th>Candidate</th><th>Restored</th></tr></thead><tbody>{field_rows}</tbody></table></div>" if field_rows else ""}
                  <details class="tech-details" style="margin-top:10px;">
                    <summary>Inspect raw JSON request &amp; responses</summary>
                    <div class="tech-body">
                      <p class="small"><strong>Request:</strong></p><pre class="code-pre">{e(str(comp['request_payload']))}</pre>
                      <p class="small"><strong>Faulty response:</strong></p><pre class="code-pre">{e(str(comp['before_body'])[:1400])}</pre>
                      {f"<p class='small'><strong>Candidate response:</strong></p><pre class='code-pre'>{e(str(comp['candidate_body'])[:1400])}</pre>" if comp['candidate_body'] else ""}
                      {f"<p class='small'><strong>Post-recovery response:</strong></p><pre class='code-pre'>{e(str(comp['post_body'])[:1400])}</pre>" if comp['post_body'] else ""}
                    </div>
                  </details>
                </div>
                """
            api_visual_html = f"<section id='api-evidence'><h2>Visual API &amp; Business Logic Comparison</h2>{ac_cards}</section>"

        # ── Side-by-Side Source Code Evidence & Git Diff Section ──
        source_code_html = ""
        if source_evidence:
            se_blocks = ""
            for entry in source_evidence:
                file_blocks = ""
                for fobj in entry["files"][:4]:
                    drows = ""
                    for r in fobj["rows"][:60]:
                        cls_l = "cd-rem" if r["kind"] == "removed" else ""
                        cls_r = "cd-add" if r["kind"] == "restored" else ""
                        drows += (
                            f"<tr>"
                            f"<td class='cd-num'>{r['curr_line'] or ''}</td><td class='cd-code {cls_l}'>{e(r['curr_code'])}</td>"
                            f"<td class='cd-num'>{r['cand_line'] or ''}</td><td class='cd-code {cls_r}'>{e(r['cand_code'])}</td>"
                            f"</tr>"
                        )
                    note_html = f"<p class='small muted'>{e(fobj['note'])}</p>" if fobj.get("note") else ""
                    trunc_html = "<p class='small muted'>Excerpt truncated for readability; full diff available under Technical Details.</p>" if fobj.get("truncated") else ""
                    file_blocks += (
                        f"<div style='margin-top:8px;'><div class='small'><strong>File:</strong> <code>{e(fobj['file'])}</code> "
                        f"<span class='muted'>(-{fobj['removed_count']} current / +{fobj['added_count']} restored)</span></div>{note_html}"
                        f"<div class='table-scroll'><table class='code-diff-tbl'>"
                        f"<colgroup><col style='width:38px'/><col style='width:calc(50% - 38px)'/><col style='width:38px'/><col style='width:calc(50% - 38px)'/></colgroup>"
                        f"<thead><tr><th colspan='2'>Current Revision (<code>{e(entry['current_short_sha'])}</code>)</th>"
                        f"<th colspan='2'>{'Verified Earlier Revision' if entry['is_restored'] else 'Candidate Revision'} (<code>{e(entry['candidate_short_sha'])}</code> {e(entry['candidate_tag'])})</th></tr></thead>"
                        f"<tbody>{drows}</tbody></table></div>{trunc_html}</div>"
                    )
                se_blocks += (
                    f"<div class='card avoid-break'><div class='row-top'>"
                    f"<strong>Revision Diff: <code>{e(entry['current_short_sha'])}</code> vs. <code>{e(entry['candidate_short_sha'])}</code> {e(entry['candidate_tag'])}</strong>"
                    f"<span class='badge' style='{_badge_style('PASS' if entry['is_restored'] else 'AWAITING_APPROVAL' if entry['status']=='AWAITING_APPROVAL' else 'ROLLBACK_BLOCKED')}'>{e(entry['certainty'])}</span></div>"
                    + (f"<p class='small muted'>Verified source location: <code>{e(entry['verified_file_hint'])}</code></p>" if entry.get("verified_file_hint") else "")
                    + f"{file_blocks}</div>"
                )
            source_code_html = f"<section id='source-evidence'><h2>Source Code Evidence &amp; Git Comparison</h2>{se_blocks}</section>"

        # ── Functional Test Results Table ──
        test_rows_html = ""
        for t in current_rev_tests:
            pid = str(t.get("probe_id") or "")
            label, why = _human_test_label(t)
            exp_t, act_t = _human_assertion_summary(t)
            st_raw = str(t.get("outcome") or t.get("status") or "")
            anchor = shot_data["by_test_id"].get(pid)
            if anchor and include_screenshots:
                ev_cell = f"<a class='link-pill' href='#{e(anchor)}'>View screenshot</a>"
            elif t.get("evidence_id"):
                ev_cell = f"<code style='white-space:nowrap;'>{e(str(t['evidence_id'])[:8])}</code>"
            elif shot_data["total_references"] > 0 and str(t.get("http_method") or "").upper() == "UI":
                ev_cell = "<span class='small muted'>No reliable capture</span>" if (include_screenshots and (candidates or recovery_results)) else "<span class='small muted'>Excluded</span>"
            else:
                ev_cell = "<span class='small muted'>—</span>"
            basic_tag = " <span class='tag-soft'>Basic check</span>" if "smoke-only" in str(t.get("expected_summary") or "").lower() else ""
            test_rows_html += (
                f"<tr>"
                f"<td><strong>{e(label)}</strong>{basic_tag}<br><span class='small muted'>{e(why)}</span>"
                f"<br><code class='id-chip'>{e(pid)}</code> <span class='small muted'>{_fmt_dur(t.get('duration_ms'))}</span></td>"
                f"<td class='wrap-cell'>{e(exp_t)}</td>"
                f"<td class='wrap-cell'>{e(act_t)}</td>"
                f"<td><span class='badge' style='{_badge_style(st_raw)}'>{e(_human_status(st_raw))}</span></td>"
                f"<td>{ev_cell}</td>"
                f"</tr>"
            )
        if not test_rows_html:
            test_rows_html = "<tr><td colspan='5' class='muted'>No functional checks were executed on the investigated revision.</td></tr>"

        compat_counts_html = (
            f"<p class='small muted' style='margin-top:8px;'>"
            f"<strong>Unique Tests:</strong> {len(unique_test_ids)} · "
            f"<strong>Current-Revision Runs:</strong> {len(current_rev_tests)} ({len(passed_tests)} passed, {len(failed_tests) + len(auto_errors)} failed/error) · "
            f"<strong>Candidate Runs:</strong> {len(cand_exec_tests)} · "
            f"<strong>Post-Recovery Runs:</strong> {len(post_exec_tests)} · "
            f"<strong>Unique Confirmed Defects:</strong> {defect_summary['unique_defect_count']}"
            + (f" ({defect_summary['supporting_finding_count']} supporting findings)" if defect_summary["supporting_finding_count"] > defect_summary["unique_defect_count"] else "")
            + "</p>"
        )

        # ── Grouped Unique Defects & Finding Explanations ──
        findings_parts: list[str] = []
        if defect_summary["unique_defects"]:
            d_cards = ""
            for d in defect_summary["unique_defects"]:
                sup_list = d["supporting_findings"]
                sup_html = ""
                if len(sup_list) > 1:
                    s_items = "".join(f"<li><strong>{e(sf.get('title',''))}</strong> — <span class='muted'>{e(sf.get('observed_behavior',''))}</span></li>" for sf in sup_list)
                    sup_html = f"<div style='margin-top:6px;'><strong class='small'>Supporting findings grouped into this defect ({len(sup_list)}):</strong><ul class='small' style='margin:4px 0 0;padding-left:18px;'>{s_items}</ul></div>"
                rc_lbl = (
                    f"<div><strong>Root cause assessment:</strong> <code>{e(d['root_cause_status'])}</code></div>"
                    if d.get("root_cause_status")
                    else "<div><strong>Root cause assessment:</strong> Not yet verified to a specific source line.</div>"
                )
                d_cards += f"""
                <div class="finding-card finding-bad avoid-break">
                  <div class="row-top">
                    <h3>{e(d['defect_id'])}: {e(d['title'])}</h3>
                    <div style="display:flex;gap:6px;flex-wrap:wrap;">
                      <span class="badge" style="{_badge_style(d['severity'])}">{e(d['severity'].upper())}</span>
                      <span class="badge" style="{_badge_style('CONFIRMED')}">Confirmed Defect</span>
                    </div>
                  </div>
                  <div class="finding-grid">
                    <div><strong>Affected route:</strong> <code>{e(d['route'])}</code>{f" · Source: <code>{e(d['affected_file'])}</code>" if d.get('affected_file') else ""}{f" · HTTP {d['http_status']}" if d.get('http_status') else ""}</div>
                    <div><strong>Expected:</strong> {e(d['expected_behavior'] or 'Not specified')}</div>
                    <div><strong>Observed:</strong> {e(d['observed_behavior'] or 'Not recorded')}</div>
                    {f"<div><strong>User impact:</strong> {e(d['functional_impact'])}</div>" if d.get('functional_impact') else ""}
                    {rc_lbl}
                    {sup_html}
                  </div>
                </div>
                """
            collapse_note = (
                f"<p class='small muted' style='margin-bottom:8px;'>Evidence-based grouping combined {defect_summary['supporting_finding_count']} related supporting finding(s) into {defect_summary['unique_defect_count']} unique defect(s).</p>"
                if defect_summary["grouped_duplicates_collapsed"] > 0 else ""
            )
            findings_parts.append(f"<h3 class='cat-h'>Unique Confirmed Application Defects ({defect_summary['unique_defect_count']})</h3>{collapse_note}{d_cards}")
        else:
            findings_parts.append("<div class='callout callout-good avoid-break'><strong>Zero confirmed application defects</strong><p class='small'>No functional application defects were confirmed within the tested scope.</p></div>")

        if auto_errors:
            err_cards = "".join(
                f"<div class='finding-card finding-warn avoid-break'><div class='row-top'><h3>{e(_human_test_label(t)[0])}</h3>"
                f"<span class='badge' style='{_badge_style('ERROR')}'>Automation Failure</span></div>"
                f"<p class='small'><strong>ID:</strong> <code>{e(t.get('probe_id',''))}</code> · {e(t.get('actual_summary') or 'Runner error.')}</p>"
                f"<p class='small muted'>Indicates a test automation, selector, or timeout issue rather than a confirmed application defect.</p></div>"
                for t in auto_errors
            )
            findings_parts.append(f"<h3 class='cat-h'>Automation Failures ({len(auto_errors)})</h3>{err_cards}")

        if sandbox_notes:
            s_cards = "".join(
                f"<div class='finding-card finding-warn avoid-break'><div class='row-top'><strong>{e(f.get('title',''))}</strong>"
                f"<span class='badge' style='{_badge_style('SANDBOX_RESTRICTION')}'>Sandbox Restriction</span></div>"
                f"<p class='small'><strong>Observed:</strong> {e(f.get('observed_behavior',''))}</p></div>"
                for f in sandbox_notes
            )
            findings_parts.append(f"<h3 class='cat-h'>Sandbox Isolation Restrictions ({len(sandbox_notes)})</h3><p class='small muted' style='margin-bottom:6px;'>External network requests are intentionally blocked inside the loopback-only sandbox and are <strong>not</strong> application defects.</p>{s_cards}")

        if suspected_findings:
            sp_cards = "".join(
                f"<div class='finding-card avoid-break'><div class='row-top'><strong>{e(f.get('title',''))}</strong>"
                f"<span class='badge' style='{_badge_style(f.get('verification_status',''))}'>{e(_human_status(f.get('verification_status','')))}</span></div>"
                f"<p class='small'>{e(f.get('observed_behavior',''))}</p></div>"
                for f in suspected_findings
            )
            findings_parts.append(f"<h3 class='cat-h'>Suspected &amp; Static Observations ({len(suspected_findings)})</h3>{sp_cards}")

        if expected_findings:
            ex_cards = "".join(
                f"<div class='finding-card avoid-break'><div class='row-top'><strong>{e(f.get('title',''))}</strong>"
                f"<span class='badge' style='{_badge_style('EXPECTED_BEHAVIOUR')}'>Expected Behaviour</span></div>"
                f"<p class='small'>{e(f.get('observed_behavior',''))}</p></div>"
                for f in expected_findings
            )
            findings_parts.append(f"<h3 class='cat-h'>Expected Behaviour Notes ({len(expected_findings)})</h3>{ex_cards}")

        # ── AI Grounding Notice ──
        ai_audit_banner = ""
        if ai_grounding["has_conflicts"]:
            notes_html = "".join(
                f"<li><strong>{e(n['agent_name'].replace('_',' ').title())}</strong> ({e(n['classification'])}): {e(n['issue'])} "
                f"<em>Deterministic summary:</em> {e(n['deterministic_replacement'])}</li>"
                for n in ai_grounding["notes"]
            )
            ai_audit_banner = (
                "<div class='callout callout-warn avoid-break'>"
                "<strong>Deterministic Evidence Grounding Notice</strong>"
                "<p class='small'>An AI-generated summary overstated or diverged from executable evidence. Deterministic test outcomes remain authoritative; original model output is preserved under Technical Details.</p>"
                f"<ul class='small' style='margin:6px 0 0;padding-left:18px;'>{notes_html}</ul>"
                "</div>"
            )

        # ── Requirement Coverage Section ──
        req_section_html = ""
        if req_items:
            def _clean_req_cell(val: Any) -> str:
                txt = str(val or "—").strip()
                txt = txt.replace("assert_numeric_delta", "change in numerical value")
                txt = txt.replace("assert_state_change", "observable state change")
                txt = txt.replace("[smoke-only]", "(basic check)")
                if len(txt) > 160 and ("{" in txt or "[" in txt):
                    return txt[:157].rstrip() + "… (see technical details)"
                return txt

            r_rows = "".join(
                f"<tr><td><strong>{e(r.get('id',''))}</strong></td>"
                f"<td class='wrap-cell'>{e(r.get('statement',''))}<br><small class='muted'>{e(r.get('component',''))}</small></td>"
                f"<td><span class='badge' style='{_badge_style(r.get('status',''))}'>{e(_human_status(r.get('status','')))}</span></td>"
                f"<td class='wrap-cell small'>{e(_clean_req_cell(r.get('expected_value') or r.get('expected')))}</td>"
                f"<td class='wrap-cell small'>{e(_clean_req_cell(r.get('actual_value') or r.get('reason')))}</td>"
                f"<td><code>{e(', '.join(r.get('linked_test_ids') or []) or 'none')}</code></td></tr>"
                for r in req_items
            )
            r_raw_items = "".join(
                f"<tr><td><code>{e(r.get('id',''))}</code></td><td class='wrap-cell'><small>{e(r.get('expected_value') or r.get('expected') or '—')}</small></td>"
                f"<td class='wrap-cell'><small>{e(r.get('actual_value') or r.get('reason') or '—')}</small></td></tr>"
                for r in req_items
            )
            verdict_code = str(req_cov.get("verdict") or "INCONCLUSIVE")
            mismatch_note = ""
            if test_pass_pct is not None and req_pct is not None and abs(test_pass_pct - req_pct) >= 1.0:
                mismatch_note = (
                    f"<div class='callout callout-warn' style='margin:10px 0;'>"
                    f"<strong>Why {test_pass_pct:.0f}% test pass differs from {req_pct:.0f}% requirement coverage:</strong> "
                    f"{len(passed_tests)}/{len(current_rev_tests)} executed checks passed, while {req_verified}/{req_total} requirements were fully verified. "
                    f"Some requirements could not be fully verified and must not be assumed defect-free.</div>"
                )
            req_section_html = (
                f"<section id='requirements'><h2>Requirement Coverage &amp; Honest Verdict</h2>"
                f"<div class='card avoid-break'>"
                f"<div class='row-top'><strong>Outcome: {e(_human_status(verdict_code))}</strong>"
                f"<span class='badge' style='{_badge_style(verdict_code)}'>Coverage: {e(req_cov.get('coverage_pct',0))}%</span></div>"
                f"<p class='small muted'>Requirements: {req_cov.get('total_requirements',0)} total · "
                f"{req_cov.get('passed',0)} verified · {req_cov.get('failed',0)} failed · "
                f"{req_cov.get('partially_verified',0)} partially verified · {req_cov.get('not_executed',0)} untested · "
                f"{req_cov.get('unsupported',0)} unsupported</p>"
                f"{mismatch_note}"
                f"<div class='table-scroll'><table><thead><tr><th>ID</th><th>Requirement &amp; Area</th><th>Status</th><th>Expected</th><th>Actual / Reason</th><th>Checks</th></tr></thead><tbody>{r_rows}</tbody></table></div>"
                f"<details class='tech-details' style='margin-top:10px;'><summary>Technical requirement verdict &amp; raw assertion details</summary>"
                f"<div class='tech-body'><p class='small muted'>Technical verdict code: <code>{e(verdict_code)}</code></p>"
                f"<div class='table-scroll'><table><thead><tr><th>ID</th><th>Raw Expected</th><th>Raw Actual / Selector Detail</th></tr></thead><tbody>{r_raw_items}</tbody></table></div></div></details>"
                f"</div></section>"
            )

        # ── Multi-Agent Five-Stage Workflow (honest timings!) ──
        agent_by_name = {str(a.get("agent_name") or ""): a for a in agents}
        grounding_by_agent = {n["agent_name"]: n["deterministic_replacement"] for n in ai_grounding["notes"]}
        if is_clean_mode_a and not agents:
            workflow_html = (
                "<div class='callout callout-good avoid-break'>"
                "<strong>All executed functional checks passed. Additional incident investigation was unnecessary.</strong>"
                "<p class='small'>The five incident-investigation agents are only invoked when confirmed failures require deeper diagnosis.</p>"
                "</div>"
            )
        else:
            stage_cards = ""
            for idx, (aname, alabel, adesc) in enumerate(_AGENT_META, start=1):
                a = agent_by_name.get(aname)
                if a:
                    astatus = str(a.get("status") or "COMPLETED")
                    exec_mode = f"AI-assisted ({a.get('model_used','')})" if a.get("used_real_llm") else ("Not invoked" if astatus.upper() == "SKIPPED" else "Deterministic execution")
                    summary = grounding_by_agent.get(aname) or str(a.get("decision_summary") or "Completed stage.")
                    over_tag = " <span class='tag-soft'>Grounded summary</span>" if aname in grounding_by_agent else ""
                    dur = _fmt_dur(a.get("duration_ms"), allow_unavailable=(astatus.upper() == "COMPLETED"))
                    ev_refs_cnt = len(a.get("evidence_references") or [])
                    ev_note = f"{ev_refs_cnt} evidence ref(s)" if ev_refs_cnt else ""
                else:
                    astatus = "SKIPPED"
                    exec_mode = "Not invoked"
                    summary = "Skipped because all executed functional checks passed." if is_clean_mode_a else "Not executed during this investigation."
                    over_tag = ""
                    dur = "—"
                    ev_note = ""
                stage_cards += (
                    f"<div class='agent-step avoid-break'>"
                    f"<div class='agent-num'>{idx}</div>"
                    f"<div class='agent-body'>"
                    f"<div class='row-top'><strong>{e(alabel)}{over_tag}</strong>"
                    f"<span class='badge' style='{_badge_style(astatus)}'>{e(_human_status(astatus))}</span></div>"
                    f"<div class='small muted'>{e(adesc)}</div>"
                    f"<p class='small' style='margin-top:4px;'>{e(summary)}</p>"
                    f"<div class='agent-meta'><span>{e(exec_mode)}</span><span>{e(dur)}</span>"
                    + (f"<span>{ev_note}</span>" if ev_note else "")
                    + "</div></div></div>"
                )
            workflow_html = f"<div class='agent-pipeline'>{stage_cards}</div>"

        # ── Recovery Revision Timeline ──
        recovery_section_html = ""
        if candidates or approvals or recovery_results:
            cand_by_sha = {str(c.get("candidate_commit_sha") or ""): c for c in candidates}
            curr_sha = str(inv.get("current_commit_sha") or "")
            timeline_commits: list[dict[str, Any]] = []
            if repo_commits:
                timeline_commits = list(reversed(repo_commits))
            else:
                seen_shas: set[str] = set()
                for c in reversed(candidates):
                    cs = str(c.get("candidate_commit_sha") or "")
                    if cs and cs not in seen_shas:
                        seen_shas.add(cs)
                        timeline_commits.append({
                            "commit_sha": cs,
                            "short_sha": c.get("candidate_short_sha") or cs[:10],
                            "message": c.get("candidate_message") or "",
                            "tags": [c["candidate_tag"]] if c.get("candidate_tag") else [],
                        })
                if curr_sha and curr_sha not in seen_shas:
                    timeline_commits.append({
                        "commit_sha": curr_sha,
                        "short_sha": curr_sha[:10],
                        "message": "Current investigated revision",
                        "tags": [f"v{inv['app_version']}"] if inv.get("app_version") else [],
                    })

            rev_cards = ""
            for rc in timeline_commits:
                rsha = str(rc.get("commit_sha") or "")
                cand = cand_by_sha.get(rsha)
                is_curr = (rsha == curr_sha)
                tags = ", ".join(rc.get("tags") or []) or (cand.get("candidate_tag") if cand else "") or ""
                if is_curr and inv.get("reproduced"):
                    st_key = "FAIL"
                    st_lbl = "Faulty Revision"
                elif cand:
                    st_key = str(cand.get("status") or "")
                    st_lbl = _human_status(st_key)
                else:
                    st_key = "PENDING"
                    st_lbl = "Not Evaluated"
                detail_lines = ""
                if cand:
                    detail_lines = (
                        f"<div class='small'>Incident: <strong>{'Fixed' if cand.get('repro_fixed') else 'Still Fails'}</strong> · "
                        f"Regression: <strong>{cand.get('regression_passed',0)}/{cand.get('regression_total',0)}</strong></div>"
                        + (f"<div class='small' style='color:#9a3420;margin-top:3px;'><strong>Blocked:</strong> {e(cand.get('block_reason'))}</div>" if cand.get("block_reason") else "")
                        + ("<div class='small' style='color:#2e5a33;margin-top:3px;'><strong>Eligible candidate</strong></div>" if cand.get("eligible_for_approval") and cand.get("status") != "ROLLBACK_SUCCESSFUL" else "")
                    )
                elif is_curr:
                    detail_lines = f"<div class='small'>Reproduced: <strong>{'Yes' if inv.get('reproduced') else 'No'} ({inv.get('reproduction_failures',0)}/{inv.get('reproduction_attempts',0)})</strong></div>"
                rev_cards += (
                    f"<div class='rev-card avoid-break' style='border-top:3px solid {'#9a3420' if st_key in ('FAIL','ROLLBACK_BLOCKED') else '#2e5a33' if st_key=='ROLLBACK_SUCCESSFUL' else '#825a12' if st_key in ('AWAITING_APPROVAL','INSUFFICIENT_REGRESSION_COVERAGE') else '#b9bcb0'}'>"
                    f"<div class='row-top'><code>{e(rc.get('short_sha') or rsha[:10])}</code>"
                    + (f"<span class='tag-soft'>{e(tags)}</span>" if tags else "")
                    + "</div>"
                    f"<div class='small' style='font-weight:600;margin:4px 0;'>{e(rc.get('message',''))}</div>"
                    f"<span class='badge' style='{_badge_style(st_key)}'>{e(st_lbl)}</span>"
                    f"<div style='margin-top:6px;'>{detail_lines}</div></div>"
                )

            primary_cand = (
                next((c for c in candidates if c.get("status") == "ROLLBACK_SUCCESSFUL"), None)
                or next((c for c in candidates if c.get("eligible_for_approval")), None)
                or (candidates[0] if candidates else None)
            )
            compare_html = ""
            if primary_cand:
                cid = primary_cand.get("id")
                before_by_probe = {str(t.get("probe_id") or ""): t for t in tests if t.get("phase") in ("reproduction", "experiment", "functional_test")}
                after_by_probe = {str(t.get("probe_id") or ""): t for t in tests if t.get("phase") == "candidate_verification" and t.get("candidate_id") == cid}
                comp_rows_html = ""
                for mr in (primary_cand.get("comparison_matrix") or []):
                    pid = str(mr.get("probe_id") or "")
                    b_t = before_by_probe.get(pid)
                    a_t = after_by_probe.get(pid)
                    lbl, _ = _human_test_label(a_t or b_t or {"probe_id": pid, "name": mr.get("name", pid)})
                    b_txt = str(mr.get("before_summary") or (b_t or {}).get("actual_summary") or "—")
                    a_txt = str(mr.get("after_summary") or (a_t or {}).get("actual_summary") or "—")
                    if b_txt.lower() == "status=pass":
                        b_txt = "Passed"
                    if a_txt.lower() == "status=pass":
                        a_txt = "Passed"
                    comp_rows_html += (
                        f"<tr><td><strong>{e(lbl)}</strong></td>"
                        f"<td class='wrap-cell'>{e(b_txt)}</td>"
                        f"<td class='wrap-cell'>{e(a_txt)}</td>"
                        f"<td><span class='badge' style='{_badge_style(mr.get('outcome',''))}'>{e(_human_status(str(mr.get('outcome') or '')))}</span></td></tr>"
                    )
                is_exec_ok = any(r.get("candidate_id") == cid and str(r.get("status") or "").upper() == "ROLLBACK_SUCCESSFUL" for r in recovery_results)
                right_lbl = (
                    f"Restored ({primary_cand.get('candidate_tag') or ''} {primary_cand.get('candidate_short_sha','')[:10]})"
                    if is_exec_ok
                    else f"Candidate Preview ({primary_cand.get('candidate_tag') or ''} {primary_cand.get('candidate_short_sha','')[:10]} — Not Deployed)"
                )
                compare_html = (
                    f"<div class='card avoid-break'><h3 class='sub-h'>Revision Check Comparison</h3>"
                    f"<div class='table-scroll'><table><thead><tr><th>Check</th><th>Current ({e(curr_sha[:10])})</th><th>{e(right_lbl)}</th><th>Outcome</th></tr></thead>"
                    f"<tbody>{comp_rows_html}</tbody></table></div></div>"
                )

            rec_status_banner = ""
            if not recovery_results:
                rec_status_banner = (
                    "<div class='callout callout-info avoid-break'><strong>Candidate verification vs. executed recovery</strong>"
                    "<p class='small'>Candidate testing ran inside a disposable sandbox only. No rollback has been executed. The original source repository remains unchanged.</p></div>"
                )

            recovery_section_html = (
                f"<section id='recovery'><h2>Recovery &amp; Git Revision Timeline</h2>"
                f"{rec_status_banner}<div class='rev-grid'>{rev_cards}</div>{compare_html}</section>"
            )

        # ── Human Approval Audit ──
        approval_rows = "".join(
            f"<tr><td><span class='badge' style='{_badge_style(a.get('decision',''))}'>{e(_human_status(a.get('decision','')))}</span></td>"
            f"<td>{e(a.get('approver_name',''))}</td><td><code>{e((a.get('bound_commit_sha') or '')[:10])}</code></td>"
            f"<td class='wrap-cell'>{e(a.get('comment') or '')}</td><td style='white-space:nowrap'>{_fmt_date(a.get('decided_at'))}</td></tr>"
            for a in approvals
        ) or "<tr><td colspan='5' class='muted'>No human approval decisions recorded.</td></tr>"

        # ── Technical Details Appendix ──
        m_cols = matrix.get("columns") or []
        m_rows = matrix.get("rows") or []
        if m_cols and m_rows:
            head_cells = "".join(f"<th>{e(c.get('name', c.get('probe_id')))}<br><small>{e(c.get('method',''))} {e(c.get('endpoint',''))}</small></th>" for c in m_cols)
            body_rows = ""
            for r in m_rows:
                tds = "".join(
                    f"<td><span class='badge' style='{_badge_style((r.get('cells',{}).get(c['probe_id']) or {}).get('status','NOT_EXECUTED'))}'>"
                    f"{e(((r.get('cells',{}).get(c['probe_id']) or {}).get('status','NOT_EXECUTED')).replace('_',' ').title())}</span></td>"
                    for c in m_cols
                )
                body_rows += f"<tr><td><strong>{e(r.get('code',''))}</strong> {e(r.get('title',''))}</td>{tds}<td><span class='badge' style='{_badge_style(r.get('status',''))}'>{e(r.get('status',''))}</span></td></tr>"
            matrix_html = f"<div class='table-scroll'><table><thead><tr><th>Hypothesis</th>{head_cells}<th>Verdict</th></tr></thead><tbody>{body_rows}</tbody></table></div>"
        elif matrix.get("is_legacy_matrix") and (hyps and mode != "repo_analysis"):
            matrix_html = "<p class='muted small'>Detailed evidence matrix unavailable for legacy run.</p>"
        elif hyps:
            matrix_html = "<p class='muted small'>No hypothesis-to-experiment matrix cells were recorded for this run.</p>"
        else:
            matrix_html = "<p class='muted small'>No matrix observations recorded.</p>"

        hyp_cards = "".join(
            f"<div class='card avoid-break'><div class='row-top'><strong>{e(h.get('code',''))}: {e(h.get('title',''))}</strong>"
            f"<span class='badge' style='{_badge_style(h.get('status',''))}'>{e(h.get('status',''))}</span></div>"
            f"<p class='small'>{e(h.get('causal_claim') or h.get('explanation',''))}</p>"
            f"<p class='small muted'><strong>Rationale:</strong> {e(h.get('decision_rationale',''))}</p>"
            f"<p class='small muted'>Supporting: {len(h.get('supporting_evidence') or [])} · Contradicting: {len(h.get('contradicting_evidence') or [])} · Heuristic score (not a probability): {h.get('evidence_score')}</p></div>"
            for h in hyps
        ) or "<p class='muted small'>No competing hypotheses recorded.</p>"

        agent_rows = "".join(
            f"<tr><td><strong>{e(a.get('agent_name','').replace('_',' ').title())}</strong><br><small class='muted'>{e(a.get('agent_role',''))}</small></td>"
            f"<td><span class='badge' style='{_badge_style(a.get('status',''))}'>{e(a.get('status',''))}</span></td>"
            f"<td>{'Real LLM (' + e(a.get('model_used','')) + ')' if a.get('used_real_llm') else 'Deterministic'}</td>"
            f"<td class='wrap-cell'>{e(a.get('decision_summary',''))}</td>"
            f"<td>{a.get('prompt_tokens',0)} / {a.get('output_tokens',0)}</td>"
            f"<td style='white-space:nowrap'>{e(_fmt_dur(a.get('duration_ms'), allow_unavailable=(str(a.get('status','')).upper()=='COMPLETED')))}</td></tr>"
            for a in agents
        ) or "<tr><td colspan='6' class='muted'>No agent executions recorded for this run.</td></tr>"

        ev_rows = "".join(
            f"<tr><td class='wrap-cell'>{e(ev.get('title',''))}</td><td><code>{e(ev.get('kind',''))}</code></td>"
            f"<td><code>{e((ev.get('id') or '')[:12])}</code></td>"
            f"<td><code class='hash-cell'>{e(ev.get('sha256') or '')}</code></td>"
            f"<td>{_fmt_bytes(ev.get('size_bytes'))}</td>"
            f"<td><span class='badge' style='{_badge_style('PASS' if (ev.get('integrity') or {}).get('valid') else 'FAIL')}'>{'Verified' if (ev.get('integrity') or {}).get('valid') else e((ev.get('integrity') or {}).get('reason') or 'Failed')}</span></td></tr>"
            for ev in evidence
        ) or "<tr><td colspan='6' class='muted'>No evidence artifacts recorded.</td></tr>"

        state_evidence = audit.get("state_evidence") or []
        state_section_html = ""
        if state_evidence:
            def _fmt_nums(sn: dict[str, Any]) -> str:
                return ", ".join(f"{n.get('sel')}:{n.get('text')}" for n in (sn.get("numericEls") or [])[:3]) or "—"
            def _fmt_local(sn: dict[str, Any]) -> str:
                return ", ".join(f"{k}={str(v)[:60]}" for k, v in list((sn.get("local") or {}).items())[:3]) or "—"
            st_cards = ""
            for se in state_evidence[:8]:
                cv = se.get("captured_values") or {}
                cv_html = " · ".join(f"<code>{e(k)}</code>=<strong>{e(v)}</strong>" for k, v in list(cv.items())[:10]) if cv else "No scalar values captured."
                snaps = se.get("state_trace") or []
                snap_rows = "".join(
                    f"<tr><td><code>{e(sn.get('label',''))}</code></td><td class='wrap-cell'>{e(', '.join(sn.get('headings') or [])[:140] or '—')}</td>"
                    f"<td class='wrap-cell'><small>{e(_fmt_nums(sn))}</small></td><td class='wrap-cell'><small>{e(_fmt_local(sn))}</small></td></tr>"
                    for sn in snaps[:6]
                )
                snap_tbl = f"<div class='table-scroll'><table><thead><tr><th>Snapshot</th><th>Headings</th><th>Numeric Values</th><th>localStorage</th></tr></thead><tbody>{snap_rows}</tbody></table></div>" if snap_rows else ""
                st_cards += f"<div class='card avoid-break'><div class='row-top'><strong>{e(se.get('test_id',''))}: {e(se.get('title',''))}</strong><span class='badge' style='{_badge_style(se.get('status',''))}'>{e(se.get('status',''))}</span></div><p class='small wrap-cell'>{cv_html}</p>{snap_tbl}</div>"
            state_section_html = f"<details class='tech-details'><summary>Before / After Browser State & Value Evidence ({len(state_evidence)})</summary><div class='tech-body'>{st_cards}</div></details>"

        pages_disc = bmap.get("pages") or []
        routes_disc = dr.get("routes") or rs.get("discovered_routes") or []
        dialogs_seen = list(audit.get("dialogs_audit") or bmap.get("dialogs") or [])
        if not dialogs_seen:
            for pg in pages_disc:
                dialogs_seen.extend(pg.get("dialogs") or [])
        dialog_section_html = ""
        if dialogs_seen:
            d_rows = "".join(
                f"<tr><td><code>{e(d.get('source_phase','discovery'))}</code></td><td><code>{e(d.get('type',''))}</code></td>"
                f"<td class='wrap-cell'>{e(d.get('message',''))}</td><td class='wrap-cell'>{e(d.get('trigger',''))}</td>"
                f"<td><span class='badge' style='{_badge_style('PASS' if d.get('action')=='accept' else 'INCONCLUSIVE')}'>{e(d.get('action',''))}</span></td>"
                f"<td><code>{e(d.get('input') or '—')}</code></td><td>{'Yes' if d.get('limit_hit') else 'No'}</td></tr>"
                for d in dialogs_seen[:30]
            )
            dialog_section_html = f"<details class='tech-details'><summary>JavaScript Dialog Audit ({len(dialogs_seen)})</summary><div class='tech-body'><div class='table-scroll'><table><thead><tr><th>Phase</th><th>Type</th><th>Message</th><th>Trigger</th><th>Action</th><th>Input Supplied</th><th>Limit Hit</th></tr></thead><tbody>{d_rows}</tbody></table></div></div></details>"

        conflict_cards = "".join(
            f"<div class='card avoid-break'><div class='row-top'><strong>{e(c.get('title',''))}</strong><span class='badge' style='{_badge_style(c.get('resolution_status',''))}'>{e(c.get('resolution_status',''))}</span></div>"
            f"<p class='small'>{e(c.get('description',''))}</p><p class='small muted'><strong>Decision:</strong> {e(c.get('final_decision') or 'Pending')}</p></div>"
            for c in conflicts
        ) or "<p class='muted small'>No conflicts detected.</p>"

        diffs_html = "".join(
            f"<div class='card avoid-break'><strong>Diff for candidate <code>{e(c.get('candidate_short_sha',''))}</code> {e(c.get('candidate_tag') or '')}</strong><pre class='code-pre'>{e(str(c.get('diff_summary'))[:4000])}</pre></div>"
            for c in candidates if c.get("diff_summary")
        ) or (f"<pre class='code-pre'>{e(str(inv.get('diff_summary'))[:4000])}</pre>" if inv.get("diff_summary") else "<p class='small muted'>No Git diffs recorded.</p>")

        audit_log_html = "".join(
            f"<tr><td style='white-space:nowrap'>{_fmt_date(ae.get('timestamp'))}</td><td><code>{e(ae.get('source',''))}</code></td>"
            f"<td><span class='badge' style='{_badge_style(ae.get('level',''))}'>{e(ae.get('level',''))}</span></td><td class='wrap-cell'>{e(ae.get('message',''))}</td></tr>"
            for ae in audit_events[-60:]
        ) or "<tr><td colspan='4' class='muted'>No execution audit events recorded.</td></tr>"

        ai_orig_html = ""
        if ai_grounding["has_conflicts"]:
            ai_orig_html = "<details class='tech-details'><summary>Original AI Prose Audit (Retained Unmodified)</summary><div class='tech-body'>" + "".join(
                f"<div class='card avoid-break'><strong>{e(n['agent_name'])}</strong><p class='small'>{e(n['original_llm_text'])}</p><p class='small muted'><strong>Why grounded:</strong> {e(n['issue'])}</p></div>"
                for n in ai_grounding["notes"]
            ) + (f"<div class='card avoid-break'><strong>Original Diagnosis Summary</strong><p class='small'>{e(ai_grounding['original_diagnosis'])}</p></div>" if ai_grounding.get("original_diagnosis") else "") + "</div></details>"

        scope_banner = (
            f"<div class='callout callout-warn avoid-break'><strong>Testing Scope Notice:</strong> {e(inv.get('scope_warning') or inv.get('diagnosis_summary',''))}"
            + (f"<br><strong>Clarification needed:</strong> {e(inv.get('clarification_prompt',''))}" if inv.get("clarification_prompt") else "")
            + "</div>"
            if (inv.get("scope_warning") or inv.get("status") == "NEEDS_CLARIFICATION") else ""
        )

        mode_label = "Mode A — Repository Analysis" if mode == "repo_analysis" else "Mode B — Incident Investigation"
        repo_display = str(inv.get("repository_identifier") or inv.get("repo_slug") or "")
        rev_short = str(inv.get("current_commit_sha") or "")[:10] or "—"
        branch_display = str(inv.get("selected_branch") or inv.get("branch") or "main")
        tech_stack = ", ".join(rs.get("frameworks") or []) or "Auto-detected"
        exec_date = _fmt_date(inv.get("started_at") or inv.get("created_at"))
        print_script = "<script>window.addEventListener('load',function(){setTimeout(function(){window.print();},300);});</script>" if auto_print else ""

        return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>ResolveQ Visual Evidence Report — {e(inv.get('title',''))}</title>
<style>
  :root {{
    --paper: #F7F6F2; --surface: #FFFEFA; --soft: #F1F1EB;
    --ink: #272C25; --muted: #565C4E; --line: #E0E1D8; --accent: #AC4C2A;
    --good: #2E5A33; --good-bg: #EAF3EA; --bad: #9A3420; --bad-bg: #FBECE9;
    --warn: #825A12; --warn-bg: #FBF3E3;
  }}
  * {{ box-sizing: border-box; }}
  html {{ scroll-behavior: smooth; }}
  body {{ margin: 0; background: var(--paper); color: var(--ink); font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif; line-height: 1.5; padding: 24px 16px 48px; }}
  .wrap {{ max-width: 1100px; margin: 0 auto; background: var(--surface); border: 1px solid var(--line); border-radius: 14px; padding: 32px 36px; box-shadow: 0 2px 10px rgba(39,44,37,0.04); }}
  .toolbar {{ display: flex; justify-content: space-between; align-items: center; gap: 12px; flex-wrap: wrap; margin-bottom: 18px; padding-bottom: 12px; border-bottom: 1px dashed var(--line); }}
  .nav-pills {{ display: flex; gap: 6px; flex-wrap: wrap; }}
  .nav-pills a {{ font-size: 11px; font-weight: 600; color: var(--muted); text-decoration: none; background: var(--soft); padding: 4px 10px; border-radius: 999px; border: 1px solid var(--line); }}
  .nav-pills a:hover {{ color: var(--ink); border-color: var(--accent); }}
  .print-btn {{ background: var(--ink); color: var(--surface); border: 0; padding: 8px 16px; border-radius: 7px; cursor: pointer; font-size: 12px; font-weight: 600; }}
  header.report-head {{ display: flex; justify-content: space-between; align-items: flex-start; gap: 20px; flex-wrap: wrap; border-bottom: 2px solid var(--accent); padding-bottom: 18px; margin-bottom: 22px; }}
  header.report-head > div:first-child {{ flex: 1 1 520px; min-width: 0; }}
  .brand-row {{ display: flex; align-items: center; gap: 12px; margin-bottom: 8px; }}
  .brand-name {{ font-size: 17px; font-weight: 700; color: var(--ink); }}
  .brand-tag {{ font-size: 11px; letter-spacing: 0.1em; color: var(--accent); font-weight: 700; text-transform: uppercase; }}
  h1 {{ margin: 4px 0 8px; font-size: 27px; font-family: Georgia, "Times New Roman", serif; font-weight: 400; line-height: 1.2; color: var(--ink); }}
  h2 {{ font-size: 17px; color: var(--ink); margin: 28px 0 12px; border-left: 3px solid var(--accent); padding-left: 10px; font-weight: 700; }}
  h3 {{ font-size: 14px; margin: 0 0 4px; color: var(--ink); }}
  .sub-h {{ font-size: 12px; margin: 0 0 10px; color: var(--muted); text-transform: uppercase; letter-spacing: 0.05em; font-weight: 700; }}
  .cat-h {{ font-size: 13px; margin: 16px 0 8px; color: var(--ink); font-weight: 700; }}
  p {{ margin: 4px 0; font-size: 13px; }}
  .small {{ font-size: 12px; }}
  .muted {{ color: var(--muted); }}
  .meta-strip {{ display: flex; gap: 6px 16px; flex-wrap: wrap; font-size: 12px; color: var(--muted); }}
  .outcome-box {{ text-align: right; min-width: 190px; flex-shrink: 0; }}
  .badge {{ display: inline-block; padding: 2px 9px; border-radius: 999px; font-size: 11px; font-weight: 600; border: 1px solid; white-space: nowrap; }}
  .badge-lg {{ font-size: 12px; padding: 5px 13px; }}
  .tag-soft {{ display: inline-block; padding: 1px 6px; border-radius: 4px; font-size: 10px; font-weight: 600; background: var(--soft); color: var(--muted); border: 1px solid var(--line); }}
  code {{ background: var(--soft); padding: 1px 5px; border-radius: 4px; font-size: 11px; color: #82361a; font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; overflow-wrap: anywhere; }}
  .id-chip {{ font-size: 10px; color: var(--muted); background: var(--paper); }}
  .hash-cell {{ font-size: 10px; word-break: break-all; display: inline-block; max-width: 240px; }}
  .summary-box {{ background: var(--paper); border: 1px solid var(--line); border-radius: 10px; padding: 18px 20px; margin-bottom: 18px; }}
  .summary-grid {{ display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 12px; margin-top: 10px; }}
  .summary-item {{ background: var(--surface); border: 1px solid var(--line); border-radius: 8px; padding: 11px 13px; }}
  .summary-item strong {{ display: block; font-size: 11px; text-transform: uppercase; letter-spacing: 0.05em; color: var(--accent); margin-bottom: 4px; }}
  .phase-grid {{ display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 12px; }}
  .meta-dl {{ display: grid; grid-template-columns: 140px 1fr; gap: 4px 10px; margin: 6px 0 0; font-size: 12px; }}
  .meta-dl dt {{ color: var(--muted); font-weight: 600; }}
  .meta-dl dd {{ margin: 0; }}
  .kpi-grid {{ display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 10px; margin: 14px 0 18px; }}
  .kpi-card {{ background: var(--paper); border: 1px solid var(--line); border-radius: 9px; padding: 12px 13px; }}
  .kpi-card.kpi-good {{ background: #f2f7f2; border-color: #c7ddc9; }}
  .kpi-card.kpi-bad {{ background: #fdf3f0; border-color: #e9c7be; }}
  .kpi-card.kpi-warn {{ background: #fcf7eb; border-color: #e8d5ab; }}
  .kpi-label {{ font-size: 10px; text-transform: uppercase; letter-spacing: 0.06em; color: var(--muted); font-weight: 700; }}
  .kpi-value {{ font-size: 20px; font-weight: 700; margin-top: 4px; color: var(--ink); }}
  .kpi-sub {{ font-size: 11px; color: var(--muted); margin-top: 2px; }}
  .charts-grid {{ display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 12px; margin-bottom: 10px; }}
  .chart-wrap {{ background: var(--paper); border: 1px solid var(--line); border-radius: 9px; padding: 12px; }}
  .chart-title {{ font-size: 11px; font-weight: 700; text-transform: uppercase; letter-spacing: 0.05em; color: var(--muted); margin-bottom: 8px; }}
  .chart-card {{ display: flex; align-items: center; gap: 14px; }}
  .chart-legend {{ flex: 1; display: grid; gap: 4px; font-size: 12px; }}
  .chart-leg-row {{ display: flex; align-items: center; gap: 6px; }}
  .chart-leg-row strong {{ margin-left: auto; }}
  .chart-dot {{ width: 9px; height: 9px; border-radius: 50%; flex-shrink: 0; }}
  .metric-distinction {{ margin: 4px 0 12px; padding: 8px 11px; background: var(--soft); border-radius: 7px; border: 1px solid var(--line); }}
  .bar-chart {{ display: grid; gap: 7px; }}
  .bar-row {{ display: grid; grid-template-columns: 165px 1fr 72px; gap: 10px; align-items: center; font-size: 12px; }}
  .bar-label {{ color: var(--ink); font-weight: 500; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }}
  .bar-track {{ height: 10px; background: var(--soft); border-radius: 999px; overflow: hidden; border: 1px solid var(--line); }}
  .bar-fill {{ height: 100%; border-radius: 999px; }}
  .bar-val {{ text-align: right; font-family: ui-monospace, monospace; font-size: 11px; color: var(--muted); }}
  .card {{ background: var(--paper); border: 1px solid var(--line); border-radius: 9px; padding: 14px 16px; margin-bottom: 12px; }}
  .row-top {{ display: flex; justify-content: space-between; align-items: flex-start; gap: 10px; flex-wrap: wrap; margin-bottom: 6px; }}
  .callout {{ border-radius: 9px; padding: 12px 15px; margin-bottom: 12px; border: 1px solid; font-size: 13px; }}
  .callout-good {{ background: var(--good-bg); border-color: #b9d5bb; color: #204225; }}
  .callout-warn {{ background: var(--warn-bg); border-color: #e6cfa0; color: #5f410d; }}
  .callout-bad {{ background: var(--bad-bg); border-color: #e7beb6; color: #7b2716; }}
  .callout-info {{ background: var(--soft); border-color: var(--line); color: var(--ink); }}
  .vrec-grid {{ display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 12px; }}
  .vrec-slot {{ background: var(--surface); border: 1px solid var(--line); border-radius: 8px; padding: 10px; }}
  .shot-grid {{ display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 14px; margin-bottom: 14px; }}
  .shot-card {{ background: var(--surface); border: 1px solid var(--line); border-radius: 10px; overflow: hidden; display: flex; flex-direction: column; }}
  .shot-img-wrap {{ background: #f4f3ee; border-bottom: 1px solid var(--line); position: relative; }}
  .shot-zoom-btn {{ display: block; width: 100%; border: 0; background: transparent; padding: 0; cursor: zoom-in; position: relative; text-align: left; }}
  .shot-zoom-btn img {{ display: block; width: 100%; height: auto; max-height: 300px; object-fit: contain; background: #f4f3ee; }}
  .shot-zoom-pill {{ position: absolute; right: 8px; bottom: 8px; background: rgba(39,44,37,0.85); color: #fffefa; font-size: 11px; font-weight: 600; padding: 3px 9px; border-radius: 999px; }}
  .shot-body {{ padding: 12px 14px; display: grid; gap: 6px; }}
  .shot-dl {{ display: grid; grid-template-columns: 74px 1fr; gap: 3px 8px; margin: 2px 0; font-size: 12px; }}
  .shot-dl dt {{ font-weight: 700; color: var(--muted); }}
  .shot-dl dd {{ margin: 0; overflow-wrap: anywhere; }}
  .shot-capture-note {{ font-size: 11px; color: var(--muted); font-style: italic; }}
  .dedup-note {{ background: var(--soft); border: 1px solid var(--line); border-radius: 6px; padding: 7px 9px; font-size: 11px; color: var(--ink); overflow-wrap: anywhere; }}
  .link-pill {{ display: inline-block; font-size: 11px; font-weight: 600; color: var(--accent); background: #fdf3ef; border: 1px solid #e7beb6; padding: 2px 8px; border-radius: 999px; text-decoration: none; white-space: nowrap; }}
  .table-scroll {{ width: 100%; overflow-x: auto; }}
  table {{ width: 100%; border-collapse: collapse; font-size: 12px; margin-top: 6px; }}
  th, td {{ text-align: left; padding: 8px 9px; border-bottom: 1px solid var(--line); vertical-align: top; }}
  th {{ color: var(--muted); font-size: 11px; font-weight: 700; background: var(--soft); text-transform: uppercase; letter-spacing: 0.03em; }}
  .wrap-cell {{ overflow-wrap: anywhere; word-break: break-word; max-width: 340px; }}
  .diff-bad {{ background: #fdf3f0; }}
  .diff-row {{ background: #fcf7eb; }}
  .val-bad {{ color: #9a3420; }}
  .val-good {{ color: #2e5a33; }}
  .code-diff-tbl {{ font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; font-size: 11px; table-layout: fixed; }}
  .code-diff-tbl td {{ padding: 2px 6px; border-bottom: 1px solid #ecece4; vertical-align: top; }}
  .cd-num {{ width: 38px; color: #7a8072; text-align: right; background: #f4f4ee; user-select: none; }}
  .cd-code {{ white-space: pre-wrap; word-break: break-word; }}
  .cd-rem {{ background: #fbece9; color: #7d2514; }}
  .cd-add {{ background: #eaf3ea; color: #1f4724; }}
  .finding-card {{ background: var(--surface); border: 1px solid var(--line); border-left: 4px solid var(--muted); border-radius: 9px; padding: 13px 15px; margin-bottom: 10px; }}
  .finding-bad {{ border-left-color: var(--bad); background: #fff9f7; }}
  .finding-warn {{ border-left-color: var(--warn); background: #fffcf5; }}
  .finding-grid {{ display: grid; gap: 4px; font-size: 12px; overflow-wrap: anywhere; }}
  .agent-pipeline {{ display: grid; gap: 8px; }}
  .agent-step {{ display: flex; gap: 12px; align-items: flex-start; background: var(--paper); border: 1px solid var(--line); border-radius: 9px; padding: 11px 14px; }}
  .agent-num {{ width: 26px; height: 26px; border-radius: 50%; background: var(--ink); color: var(--surface); font-size: 12px; font-weight: 700; display: flex; align-items: center; justify-content: center; flex-shrink: 0; margin-top: 2px; }}
  .agent-body {{ flex: 1; min-width: 0; }}
  .agent-meta {{ display: flex; gap: 12px; flex-wrap: wrap; font-size: 11px; color: var(--muted); margin-top: 5px; }}
  .rev-grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(220px, 1fr)); gap: 10px; margin-bottom: 12px; }}
  .rev-card {{ background: var(--paper); border: 1px solid var(--line); border-radius: 9px; padding: 12px 13px; }}
  details.tech-details {{ background: var(--paper); border: 1px solid var(--line); border-radius: 9px; margin-bottom: 10px; overflow: hidden; }}
  details.tech-details summary {{ padding: 11px 14px; cursor: pointer; font-weight: 600; font-size: 13px; color: var(--ink); background: var(--soft); list-style: none; }}
  details.tech-details summary::-webkit-details-marker {{ display: none; }}
  details.tech-details summary::before {{ content: "▸ "; color: var(--accent); }}
  details.tech-details[open] summary::before {{ content: "▾ "; }}
  .tech-body {{ padding: 12px 14px; background: var(--surface); }}
  .code-pre {{ background: var(--ink); color: #d8dfce; padding: 10px 12px; border-radius: 7px; font-size: 11px; overflow-x: auto; white-space: pre-wrap; word-break: break-word; margin: 6px 0; }}
  .lightbox {{ position: fixed; inset: 0; background: rgba(39,44,37,0.88); display: none; align-items: center; justify-content: center; padding: 24px; z-index: 9999; }}
  .lightbox.open {{ display: flex; }}
  .lightbox-inner {{ background: var(--surface); border-radius: 12px; max-width: 96vw; max-height: 92vh; overflow: auto; padding: 16px; }}
  .lightbox-inner img {{ display: block; max-width: 90vw; max-height: 75vh; height: auto; border: 1px solid var(--line); border-radius: 6px; }}
  .lightbox-head {{ display: flex; justify-content: space-between; align-items: center; gap: 12px; margin-bottom: 10px; }}
  .lightbox-close {{ background: var(--ink); color: var(--surface); border: 0; border-radius: 6px; padding: 5px 12px; cursor: pointer; font-size: 12px; font-weight: 600; }}
  .avoid-break {{ break-inside: avoid; page-break-inside: avoid; }}
  footer.report-foot {{ margin-top: 28px; border-top: 1px solid var(--line); padding-top: 14px; font-size: 11px; color: var(--muted); text-align: center; }}
  @media (max-width: 820px) {{
    .wrap {{ padding: 20px 16px; }}
    .kpi-grid {{ grid-template-columns: repeat(2, minmax(0, 1fr)); }}
    .charts-grid, .phase-grid, .vrec-grid {{ grid-template-columns: 1fr; }}
    .bar-row {{ grid-template-columns: 120px 1fr 60px; }}
    .outcome-box {{ text-align: left; }}
  }}
  @media (max-width: 640px) {{
    .summary-grid, .shot-grid {{ grid-template-columns: 1fr; }}
  }}
  @page {{ size: A4; margin: 12mm; }}
  @media print {{
    body {{ background: #fff; padding: 0; font-size: 11px; }}
    .wrap {{ border: 0; box-shadow: none; padding: 0; max-width: 100%; border-radius: 0; }}
    .no-print, .lightbox {{ display: none !important; }}
    .shot-grid, .phase-grid {{ grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 10px; }}
    .kpi-grid {{ grid-template-columns: repeat(4, minmax(0, 1fr)); }}
    .charts-grid {{ grid-template-columns: repeat(3, minmax(0, 1fr)); }}
    .shot-zoom-btn img {{ max-height: 220px; object-fit: contain; }}
    h2 {{ page-break-after: avoid; break-after: avoid; margin-top: 18px; }}
  }}
</style>
</head>
<body>
<div class="wrap">
  <div class="toolbar no-print">
    <nav class="nav-pills" aria-label="Report sections">
      <a href="#summary">Summary</a>
      {"<a href='#phases'>Before &amp; After</a>" if phase_metrics['post_recovery'] else ""}
      <a href="#metrics">Metrics</a>
      <a href="#screenshots">Screenshots</a>
      {"<a href='#api-evidence'>API Comparison</a>" if api_comparisons else ""}
      {"<a href='#source-evidence'>Code Diff</a>" if source_evidence else ""}
      <a href="#tests">Tests</a>
      <a href="#findings">Defects</a>
      {"<a href='#requirements'>Requirements</a>" if req_items else ""}
      <a href="#agents">Agents</a>
      {"<a href='#recovery'>Recovery</a>" if (candidates or approvals or recovery_results) else ""}
      <a href="#technical">Technical Details</a>
    </nav>
    <button type="button" class="print-btn" onclick="window.print()">Print / Save as PDF</button>
  </div>

  <header class="report-head">
    <div>
      <div class="brand-row">
        {_RESOLVEQ_LOGO_SVG}
        <div>
          <div class="brand-name">ResolveQ</div>
          <div class="brand-tag">Investigate · Verify · Recover</div>
        </div>
      </div>
      <h1>{e(inv.get('title', 'Investigation Report'))}</h1>
      <div class="meta-strip">
        <span><strong>Repository:</strong> <code>{e(repo_display)}</code></span>
        <span><strong>Branch:</strong> <code>{e(branch_display)}</code></span>
        <span><strong>Revision:</strong> <code>{e(rev_short)}</code></span>
        <span><strong>Mode:</strong> {e(mode_label)}</span>
        <span><strong>Executed:</strong> {e(exec_date)}</span>
        <span><strong>Duration:</strong> {_fmt_dur(active_dur)}</span>
        <span><strong>ID:</strong> <code>{e(inv_id)}</code></span>
      </div>
    </div>
    <div class="outcome-box">
      <span class="badge badge-lg" style="{_badge_style(outcome_badge)}">{e(outcome_label)}</span>
      <div class="small muted" style="margin-top:6px;">Recovery: <strong>{e(_human_status(str(inv.get('recovery_status') or 'NOT_REQUIRED')))}</strong></div>
      <div class="small muted">Stack: {e(tech_stack)}</div>
    </div>
  </header>

  {scope_banner}

  <section id="summary">
    <div class="summary-box avoid-break">
      <h2 style="margin-top:0;">Executive Summary</h2>
      <div class="summary-grid">
        <div class="summary-item"><strong>1. What was tested?</strong><p>{e(plain['what_tested'])}</p></div>
        <div class="summary-item"><strong>2. What happened?</strong><p>{e(plain['what_happened'])}</p></div>
        <div class="summary-item"><strong>3. What problems were confirmed?</strong><p>{e(plain['problems_confirmed'])}</p></div>
        <div class="summary-item"><strong>4. What remains unverified?</strong><p>{e(plain['remains_unverified'])}</p></div>
      </div>
      <div class="summary-item" style="margin-top:10px;border-left:3px solid var(--accent);">
        <strong>5. Recommended action</strong>
        <p>{e(plain['action_recommended'])}</p>
      </div>
      {(
        f"<div class='summary-grid' style='margin-top:10px;'>"
        f"<div class='summary-item'><strong>Reported incident</strong><p class='small'>{e(inv.get('incident_description'))}</p></div>"
        f"<div class='summary-item'><strong>Expected behaviour</strong><p class='small'>{e(inv.get('expected_behavior') or 'Not explicitly specified')}</p></div>"
        f"</div>"
      ) if (inv.get('incident_description') and mode != 'repo_analysis') else ""}
    </div>
  </section>

  {ai_audit_banner}
  {phase_panel_html}

  <section id="metrics">
    <h2>Key Metrics &amp; Visual Overview</h2>
    {metrics_html}
    {charts_html}
  </section>

  {screenshot_section}
  {api_visual_html}
  {source_code_html}

  <section id="tests">
    <h2>Functional Test Results</h2>
    <div class="card">
      <div class="table-scroll">
        <table>
          <thead><tr><th>What Was Tested &amp; Why It Matters</th><th>Expected Behaviour</th><th>Actual Observed Behaviour</th><th>Result</th><th>Evidence</th></tr></thead>
          <tbody>{test_rows_html}</tbody>
        </table>
      </div>
      {compat_counts_html}
    </div>
  </section>

  <section id="findings">
    <h2>Confirmed Defects &amp; Finding Classification</h2>
    {''.join(findings_parts)}
  </section>

  {req_section_html}

  <section id="agents">
    <h2>Multi-Agent Investigation Workflow</h2>
    {workflow_html}
  </section>

  {recovery_section_html}

  <section id="approvals">
    <h2>Human Approval Audit</h2>
    <div class="card avoid-break">
      <div class="table-scroll">
        <table>
          <thead><tr><th>Decision</th><th>Reviewer</th><th>Bound Commit</th><th>Note</th><th>Timestamp</th></tr></thead>
          <tbody>{approval_rows}</tbody>
        </table>
      </div>
    </div>
  </section>

  <section id="technical">
    <h2>Technical Details &amp; Verification Appendix</h2>
    <p class="small muted" style="margin-bottom:10px;">Expand any section below to inspect exact identifiers, raw payloads, checksums, diffs, and AI audit records.</p>

    <details class="tech-details">
      <summary>Five-Agent Execution Timeline ({len(agents)} recorded)</summary>
      <div class="tech-body">
        <div class="table-scroll">
          <table>
            <thead><tr><th>Agent</th><th>Status</th><th>Inference</th><th>Decision Summary</th><th>Tokens (in/out)</th><th>Duration</th></tr></thead>
            <tbody>{agent_rows}</tbody>
          </table>
        </div>
      </div>
    </details>

    {ai_orig_html}

    <details class="tech-details">
      <summary>Hypothesis vs. Evidence Matrix ({len(hyps)} hypotheses)</summary>
      <div class="tech-body">{matrix_html}<div style="margin-top:10px;">{hyp_cards}</div></div>
    </details>

    <details class="tech-details">
      <summary>Detected Conflicts &amp; Resolution ({len(conflicts)})</summary>
      <div class="tech-body">{conflict_cards}</div>
    </details>

    {state_section_html}
    {dialog_section_html}

    <details class="tech-details">
      <summary>Git Differences</summary>
      <div class="tech-body">{diffs_html}</div>
    </details>

    <details class="tech-details">
      <summary>SHA-256 Evidence Integrity Ledger ({valid_ev}/{ev_total} valid)</summary>
      <div class="tech-body">
        <div class="table-scroll">
          <table>
            <thead><tr><th>Artifact</th><th>Kind</th><th>Evidence ID</th><th>SHA-256 Checksum</th><th>Size</th><th>Integrity</th></tr></thead>
            <tbody>{ev_rows}</tbody>
          </table>
        </div>
      </div>
    </details>

    <details class="tech-details">
      <summary>Execution Audit Log ({len(audit_events)} event(s))</summary>
      <div class="tech-body">
        <div class="table-scroll">
          <table><thead><tr><th>Timestamp</th><th>Source</th><th>Level</th><th>Message</th></tr></thead><tbody>{audit_log_html}</tbody></table>
        </div>
      </div>
    </details>

    <details class="tech-details">
      <summary>Timing Breakdown &amp; Remaining Uncertainty</summary>
      <div class="tech-body">
        <p class="small"><strong>Timing breakdown:</strong> Active: {_fmt_dur(active_dur)} · AI inference: {_fmt_dur(timing.get('ai_inference_duration_ms'))} · Approval wait: {_fmt_dur(timing.get('approval_wait_duration_ms'))} · Recovery verify: {_fmt_dur(timing.get('recovery_verify_duration_ms'))}</p>
        <p class="small"><strong>Discovery scope:</strong> {len(pages_disc)} discovered page(s) · {len(routes_disc)} discovered API route(s) · {e(inv.get('source_url') or 'local repository')}</p>
        <p class="small muted"><strong>Remaining Uncertainty &amp; Limitations:</strong> Heuristic evidence score <code>S / (S + C + 1)</code> is not a calibrated probability or AI confidence score. Independent audit recorded {audit.get('duplicate_observations_filtered', 0)} duplicate observation(s) filtered and {audit.get('unresolved_conflict_count', inv.get('unresolved_conflicts', 0))} unresolved conflict(s). Local host filesystem paths and credentials are redacted. Blocked external network requests inside the sandbox are not classified as application defects.</p>
      </div>
    </details>
  </section>

  <footer class="report-foot">
    Generated by ResolveQ v{e(report.get('meta', {}).get('version') or settings.app_version)} · {e(_fmt_date(report.get('meta', {}).get('generated_at')))} · Every conclusion is linked to isolated execution evidence.
  </footer>
</div>

<div class="lightbox no-print" id="shot-lightbox" role="dialog" aria-modal="true" aria-labelledby="lb-title">
  <div class="lightbox-inner">
    <div class="lightbox-head">
      <div><strong id="lb-title">Screenshot Preview</strong><div class="small muted" id="lb-meta"></div></div>
      <button type="button" class="lightbox-close" id="lb-close">Close (Esc)</button>
    </div>
    <img id="lb-img" alt="Expanded screenshot preview" src="" />
  </div>
</div>

<script>
(function() {{
  var lb = document.getElementById('shot-lightbox');
  var lbImg = document.getElementById('lb-img');
  var lbTitle = document.getElementById('lb-title');
  var lbMeta = document.getElementById('lb-meta');
  var lbClose = document.getElementById('lb-close');
  if (!lb || !lbImg) return;
  function openShot(src, title, meta) {{ lbImg.src = src; lbTitle.textContent = title || 'Screenshot Preview'; lbMeta.textContent = meta || ''; lb.classList.add('open'); }}
  function closeShot() {{ lb.classList.remove('open'); lbImg.removeAttribute('src'); }}
  document.querySelectorAll('.shot-zoom-btn').forEach(function(btn) {{
    btn.addEventListener('click', function() {{
      var im = btn.querySelector('img');
      if (im && im.src) openShot(im.src, btn.getAttribute('data-shot-title'), btn.getAttribute('data-shot-meta'));
    }});
  }});
  lbClose.addEventListener('click', closeShot);
  lb.addEventListener('click', function(ev) {{ if (ev.target === lb) closeShot(); }});
  document.addEventListener('keydown', function(ev) {{ if (ev.key === 'Escape' && lb.classList.contains('open')) closeShot(); }});
}})();
</script>
{print_script}
</body>
</html>"""
