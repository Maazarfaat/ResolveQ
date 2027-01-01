"""Requirement-driven investigation & coverage engine (ResolveQ).

Converts natural-language incident reports + expected behaviour into discrete,
testable requirements (R1..Rn), tracks exact per-requirement execution status,
and computes honest investigation verdicts SEPARATELY from generic browser checks.

ZERO repository-specific hardcoding (works across games, calculators, carts,
forms, storage-backed UIs, APIs, and unsupported capabilities).
"""
from __future__ import annotations

import re
from typing import Any, Literal

RequirementStatus = Literal[
    "PASS",
    "FAIL",
    "PARTIALLY_VERIFIED",
    "NOT_EXECUTED",
    "UNSUPPORTED",
    "INCONCLUSIVE",
]

VerdictStatus = Literal[
    "REPRODUCED",
    "NOT_REPRODUCED",
    "INSUFFICIENT_INVESTIGATION_COVERAGE",
    "ENVIRONMENT_BLOCKED",
    "INCONCLUSIVE",
]

_SENT_SPLIT_RE = re.compile(r"(?:\r?\n\s*\r?\n|(?<=[.!?])\s+)")

_UNSUPPORTED_RE = re.compile(
    r"\b(webgl|canvas pixel|shader|audio|microphone|camera|webcam|bluetooth|"
    r"oauth|sso|2fa|captcha|stripe|paypal|credit card|smtp|email delivery|"
    r"sms|push notification|webrtc|native app|mobile gesture|pinch zoom|"
    r"drag and drop physics|concurrent multi-user|load test|10000 users)\b",
    re.IGNORECASE,
)

_CATEGORIES: list[tuple[str, re.Pattern[str], str, str]] = [
    (
        "keyboard_input",
        re.compile(r"\b(arrow|arrow key|keyboard|key press|keydown|keyup|enter key|escape|tab key|spacebar|wasd)\b", re.I),
        "press_key / key_sequence",
        "DOM/storage/state changes after keyboard input",
    ),
    (
        "reset",
        re.compile(r"\b(reset\w*|new game|restart\w*|clear all|try again|initial state|back to zero|zero out)\b", re.I),
        "click + capture_dom_state + assert_state_change",
        "State and displayed counters reset cleanly",
    ),
    (
        "storage_persistence",
        re.compile(r"\b(refresh\w*|reload\w*|persist\w*|retain\w*|preserv\w*|localstorage|sessionstorage|saved|stored)\b", re.I),
        "reload + assert_state_persistence / storage_key_equals",
        "Stored value and UI state match across page reload",
    ),
    (
        "calculation",
        re.compile(r"\b(calculat\w*|formula|arithmetic|merge\w*|add|addition|sum|total|score|discount|tax|subtotal|percent\w*|multiply|divide|subtract|2\s*\+\s*2|4\s*\+\s*4|8\s*\+\s*8|equal\s+tiles?|double)\b", re.I),
        "assert_calculation / assert_numeric_delta",
        "Numeric output matches expected arithmetic rule",
    ),
    (
        "dialog_interaction",
        re.compile(r"\b(prompt|dialog|alert|confirm|popup|modal input|enter(?:ing)? a (?:new |different )?(?:user)?name)\b", re.I),
        "handle_dialog + click + assert_text",
        "Dialog triggers, accepts supplied input, and updates UI",
    ),
    (
        "click_interaction",
        re.compile(r"\b(click\w*|button|toggle|switch|heading|display\w* updated|update\w* the)\b", re.I),
        "click + read_text + assert_text",
        "Visible element updates immediately after interaction",
    ),
    (
        "navigation",
        re.compile(r"\b(link|navigate|route|redirect|page loads|broken link|404)\b", re.I),
        "goto + http_status",
        "Target route resolves without HTTP error",
    ),
    (
        "form_validation",
        re.compile(r"\b(form|input|invalid|negative|empty field|required|validation|submit)\b", re.I),
        "fill + click + assert_text",
        "Form validates input and surfaces expected feedback",
    ),
]


def _classify_clause(clause: str) -> tuple[str, str, str]:
    if _UNSUPPORTED_RE.search(clause):
        return "unsupported", "unsupported_capability", "Outside safe headless loopback sandbox capabilities"
    for cat, rx, assertion_t, obs in _CATEGORIES:
        if rx.search(clause):
            return cat, assertion_t, obs
    return "general", "capture_dom_state", "Observable behaviour matches reported expectation"


def _clean_clauses(incident_description: str, expected_behavior: str) -> list[tuple[str, str]]:
    """Return deduplicated list of (clause_text, source) ordered from expected then incident."""
    out: list[tuple[str, str]] = []
    seen_norm: set[str] = set()

    def _push(text: str, src: str) -> None:
        # Collapse single wrapped line breaks inside prose while keeping blank-line paragraphs
        # and explicit bullet items separate so mid-sentence wraps never split a requirement!
        normalized_blocks: list[str] = []
        for para in re.split(r"\r?\n\s*\r?\n", text or ""):
            lines = [ln.strip() for ln in para.splitlines() if ln.strip()]
            if not lines:
                continue
            buf = lines[0]
            for ln in lines[1:]:
                if re.match(r"^([\-\*\•]|\d+[\.\)])\s+", ln):
                    normalized_blocks.append(buf)
                    buf = ln
                else:
                    buf = f"{buf} {ln}"
            normalized_blocks.append(buf)
        joined = "\n\n".join(normalized_blocks)
        for raw in _SENT_SPLIT_RE.split(joined):
            c = re.sub(r"^[\-\*\•\d\.\)\s]+", "", raw).strip()
            if len(c) < 10:
                continue
            # Skip meta-instructions that aren't testable requirements
            low = c.lower()
            if low.startswith(("for example", "reproduce the reported", "inspect the relevant", "investigate whether", "investigate a possible")):
                # Keep concrete formula examples like "2 + 2 = 4"
                if not re.search(r"\d+\s*[\+\-\*\/]\s*\d+\s*=", c):
                    continue
            norm = re.sub(r"[^a-z0-9]+", " ", low).strip()[:90]
            if not norm or norm in seen_norm:
                continue
            seen_norm.add(norm)
            out.append((c[:240], src))

    _push(expected_behavior, "user_expected")
    if len(out) < 2:
        _push(incident_description, "user_incident")
    # Also capture any explicit unsupported/actionable clauses from incident_description
    for raw in _SENT_SPLIT_RE.split(incident_description or ""):
        c = re.sub(r"^[\-\*\•\d\.\)\s]+", "", raw).strip()
        if len(c) >= 12 and _UNSUPPORTED_RE.search(c):
            norm = re.sub(r"[^a-z0-9]+", " ", c.lower()).strip()[:90]
            if norm not in seen_norm:
                seen_norm.add(norm)
                out.append((c[:240], "user_incident"))
    return out


def _suggest_component(clause: str, source_index: list[dict[str, Any]], app_map_pages: list[Any]) -> str:
    c_toks = set(re.findall(r"[a-zA-Z0-9_]{3,}", clause.lower()))
    best_file = ""
    best_score = 0
    for entry in source_index or []:
        hay = " ".join([
            str(entry.get("file") or ""),
            str(entry.get("symbol") or ""),
            " ".join(entry.get("behavior_tags") or []),
            " ".join(entry.get("events") or []),
            " ".join(entry.get("storage_keys") or []),
        ]).lower()
        h_toks = set(re.findall(r"[a-zA-Z0-9_]{3,}", hay))
        sc = len(c_toks & h_toks)
        if sc > best_score:
            best_score = sc
            best_file = f"{entry.get('file')}:{entry.get('line_start', 1)} ({entry.get('symbol', '')})"
    if best_file:
        return best_file
    if app_map_pages:
        return str(getattr(app_map_pages[0], "url", "/"))
    return "/"


def extract_requirements(
    incident_description: str,
    expected_behavior: str,
    *,
    source_index: list[dict[str, Any]] | None = None,
    app_map: Any = None,
    max_requirements: int = 12,
) -> list[dict[str, Any]]:
    """Dynamically decompose incident + expected behaviour into testable requirements."""
    clauses = _clean_clauses(incident_description, expected_behavior)
    pages = getattr(app_map, "pages", []) if app_map is not None else []
    reqs: list[dict[str, Any]] = []
    seen_formulas: list[str] = []

    for idx, (clause, src) in enumerate(clauses, start=1):
        # Consolidate consecutive bare arithmetic examples ("2 + 2 = 4") cleanly if already captured
        if re.fullmatch(r"\d+\s*[\+\-\*\/]\s*\d+\s*=\s*\d+", clause.strip()):
            seen_formulas.append(clause.strip())
            if reqs and reqs[-1]["category"] == "calculation":
                reqs[-1]["expected"] = (reqs[-1]["expected"] + f"; example: {clause.strip()}")[:280]
                continue

        cat, assertion_t, obs = _classify_clause(clause)
        status: RequirementStatus = "UNSUPPORTED" if cat == "unsupported" else "NOT_EXECUTED"
        reason = (
            "Requested capability is unsupported inside the isolated headless loopback sandbox."
            if cat == "unsupported"
            else "Awaiting requirement-specific executable experiment."
        )
        reqs.append({
            "id": f"R{len(reqs) + 1}",
            "statement": clause,
            "expected": clause,
            "source": src,
            "category": cat,
            "component": _suggest_component(clause, source_index or [], pages),
            "preconditions": "Application loaded in isolated loopback browser sandbox.",
            "action_type": assertion_t,
            "observable_state": obs,
            "assertion_type": assertion_t,
            "status": status,
            "linked_test_ids": [],
            "linked_hypotheses": [],
            "evidence_refs": [],
            "expected_value": None,
            "actual_value": None,
            "reason": reason,
        })
        if len(reqs) >= max_requirements:
            break

    # If the user gave a single combined description without sentence breaks, keep at least R1
    if not reqs and (incident_description or expected_behavior).strip():
        txt = (expected_behavior or incident_description).strip()[:240]
        cat, assertion_t, obs = _classify_clause(txt)
        reqs.append({
            "id": "R1",
            "statement": txt,
            "expected": txt,
            "source": "user_expected" if expected_behavior.strip() else "user_incident",
            "category": cat,
            "component": _suggest_component(txt, source_index or [], pages),
            "preconditions": "Application loaded in isolated loopback browser sandbox.",
            "action_type": assertion_t,
            "observable_state": obs,
            "assertion_type": assertion_t,
            "status": "UNSUPPORTED" if cat == "unsupported" else "NOT_EXECUTED",
            "linked_test_ids": [],
            "linked_hypotheses": [],
            "evidence_refs": [],
            "expected_value": None,
            "actual_value": None,
            "reason": "Awaiting requirement-specific executable experiment.",
        })

    return reqs


def evaluate_requirements_from_tests(
    requirements: list[dict[str, Any]],
    exec_results: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Map actual executed test results strictly onto matching requirements (no fake credit!)."""
    by_id = {str(r["test_id"]): r for r in exec_results}

    for req in requirements:
        if req["status"] == "UNSUPPORTED":
            continue
        linked = list(req.get("linked_test_ids") or [])
        matched = [by_id[tid] for tid in linked if tid in by_id]

        # Match dynamically by explicit requirement_ids declared on planned tests
        for r in exec_results:
            r_reqs = r.get("requirement_ids") or []
            if req["id"] in r_reqs and r not in matched:
                matched.append(r)
                if r["test_id"] not in linked:
                    linked.append(str(r["test_id"]))

        req["linked_test_ids"] = linked
        if not matched:
            req["status"] = "NOT_EXECUTED"
            req["reason"] = (
                "No executable requirement-specific experiment verified this requirement "
                "(generic homepage/overflow checks do not satisfy it)."
            )
            continue

        # Aggregate statuses honestly
        statuses = [str((m.get("result") or {}).get("status") or "").upper() for m in matched]
        any_partial = any(bool(m.get("partial_coverage")) for m in matched)
        ev_refs: list[str] = []
        actual_summaries: list[str] = []
        expected_summaries: list[str] = []

        for m in matched:
            res = m.get("result") or {}
            ev_refs.extend(list(m.get("evidence_ids") or [])[:2])
            asts = res.get("assertions") or []
            if asts:
                for a in asts[:3]:
                    if isinstance(a, dict):
                        actual_summaries.append(f"{a.get('assertion')}: {a.get('actual')}")
                        expected_summaries.append(f"{a.get('assertion')}: {a.get('expected')}")
            else:
                actual_summaries.append(res.get("error") or str(res.get("status")))

        req["evidence_refs"] = list(dict.fromkeys(ev_refs))[:6]
        if actual_summaries:
            req["actual_value"] = "; ".join(str(x) for x in actual_summaries if x)[:360]
        if expected_summaries:
            req["expected_value"] = "; ".join(str(x) for x in expected_summaries if x)[:360]

        if any(s == "FAIL" for s in statuses):
            req["status"] = "FAIL"
            req["reason"] = "Linked requirement-specific browser assertion failed."
        elif any(s in ("ERROR", "TIMEOUT") for s in statuses):
            req["status"] = "INCONCLUSIVE"
            req["reason"] = "Linked experiment ended in execution error or timeout."
        elif all(s == "PASS" for s in statuses) and any_partial:
            req["status"] = "PARTIALLY_VERIFIED"
            req["reason"] = (
                "Observable subset passed (e.g., interaction/state change ran), "
                "but exact invariant/formula precondition could not be deterministically forced."
            )
        elif all(s == "PASS" for s in statuses):
            # Conservative compound-condition honesty gate (generic, zero repo-specific hardcoding):
            # A generic state-change or reset assertion alone NEVER establishes unmeasured sub-conditions
            # like exact directional movement, exact initialized element counts, or exact mathematical formulas.
            stmt_low = str(req.get("statement") or "").lower()
            ast_names = {
                str(a.get("assertion") or "").lower()
                for m in matched
                for a in ((m.get("result") or {}).get("assertions") or [])
                if isinstance(a, dict)
            }
            unverified_clauses: list[str] = []
            if re.search(r"\b(corresponding direction|correct direction|in that direction|left|right|up|down)\b", stmt_low):
                if not (ast_names & {"assert_direction", "assert_position_delta", "assert_coordinates"}):
                    unverified_clauses.append("directional movement geometry was not independently asserted (only observable state change ran)")
            if re.search(r"\b(initialize|create|spawn|display|show)\s+(exactly\s+)?(one|two|three|four|five|\d+)\s+\w+", stmt_low):
                if not (ast_names & {"assert_count", "element_count", "assert_tile_count"}):
                    unverified_clauses.append("exact initialized item count was not independently asserted")
            if re.search(r"\b(twice their value|exact\w* sum|increase by the value|equal to|double|formula|discount of \d+%)\b", stmt_low):
                if not (ast_names & {"assert_calculation", "assert_exact_delta", "assert_number"}):
                    unverified_clauses.append("exact mathematical formula/invariant was not independently asserted")

            if unverified_clauses:
                req["status"] = "PARTIALLY_VERIFIED"
                req["reason"] = (
                    "Primary interaction check passed, but compound condition remains unverified: "
                    + "; ".join(unverified_clauses)
                    + "."
                )
            else:
                req["status"] = "PASS"
                req["reason"] = "Verified by executed requirement-specific browser assertion(s)."
        else:
            req["status"] = "INCONCLUSIVE"
            req["reason"] = "Mixed or incomplete assertion evidence."

    return requirements


def compute_requirement_coverage(
    requirements: list[dict[str, Any]],
    exec_results: list[dict[str, Any]],
    *,
    environment_blocked: bool = False,
) -> dict[str, Any]:
    """Compute honest coverage metrics & verdict separately from generic checks."""
    total = len(requirements)
    counts = {
        "PASS": 0,
        "FAIL": 0,
        "PARTIALLY_VERIFIED": 0,
        "NOT_EXECUTED": 0,
        "UNSUPPORTED": 0,
        "INCONCLUSIVE": 0,
    }
    missing_reasons: list[str] = []
    for req in requirements:
        st = str(req.get("status") or "NOT_EXECUTED").upper()
        counts[st] = counts.get(st, 0) + 1
        if st in ("NOT_EXECUTED", "UNSUPPORTED", "PARTIALLY_VERIFIED", "INCONCLUSIVE"):
            missing_reasons.append(f"{req['id']} ({st}): {req.get('statement', '')[:90]}")

    verified_full = counts["PASS"] + counts["FAIL"]
    pct = round((verified_full / total) * 100.0, 1) if total > 0 else 0.0

    generic_items = [r for r in exec_results if r.get("is_generic")]
    generic_passed = sum(1 for r in generic_items if str((r.get("result") or {}).get("status") or "").upper() == "PASS")

    if environment_blocked:
        verdict: VerdictStatus = "ENVIRONMENT_BLOCKED"
    elif counts["FAIL"] > 0:
        verdict = "REPRODUCED"
    elif counts["NOT_EXECUTED"] > 0 or counts["UNSUPPORTED"] > 0 or counts["PARTIALLY_VERIFIED"] > 0 or counts["INCONCLUSIVE"] > 0:
        # Never hide untested/unsupported/partial/automation-error requirements behind NOT_REPRODUCED!
        verdict = "INSUFFICIENT_INVESTIGATION_COVERAGE" if (counts["NOT_EXECUTED"] > 0 or counts["UNSUPPORTED"] > 0 or counts["PARTIALLY_VERIFIED"] > 0) else "INCONCLUSIVE"
    elif total > 0 and counts["PASS"] == total:
        verdict = "NOT_REPRODUCED"
    else:
        verdict = "INSUFFICIENT_INVESTIGATION_COVERAGE"

    return {
        "verdict": verdict,
        "total_requirements": total,
        "passed": counts["PASS"],
        "failed": counts["FAIL"],
        "partially_verified": counts["PARTIALLY_VERIFIED"],
        "not_executed": counts["NOT_EXECUTED"],
        "unsupported": counts["UNSUPPORTED"],
        "inconclusive": counts["INCONCLUSIVE"],
        "verified_requirements": verified_full,
        "coverage_pct": pct,
        "generic_checks_passed": generic_passed,
        "generic_checks_total": len(generic_items),
        "missing_reasons": missing_reasons,
    }
