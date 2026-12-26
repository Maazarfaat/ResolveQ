"""Evidence-Specific Competing Hypothesis Engine & Evidence Matrix (Phase 6A/6B).

Core integrity principles:
1. A failed reproduction test establishes that a SYMPTOM exists — it NEVER
   automatically marks every hypothesis SUPPORTED.
2. Mechanism classification inspects the ACTUAL causal text (title, causal_claim,
   explanation, predicted_behavior, category), never relying solely on the LLM's
   category label (fixes Phase 5 App 1 H2 labelled 'routing').
3. Discriminating probe assertions & Git diff symbols determine SUPPORTING vs
   CONTRADICTING vs NEUTRAL vs INCONCLUSIVE vs NOT_EXECUTED per cell.
4. When multiple hypotheses claim overlapping business-logic causes and no
   discriminating evidence distinguishes them, they remain INCONCLUSIVE rather
   than all being falsely marked SUPPORTED.
5. Unrelated evidence (e.g. unexpected HTTP 404, unrelated passing probes) is
   strictly kept NEUTRAL and never distorts a hypothesis verdict.

Heuristic evidence score (documented, bounded [0.0, 1.0]):
  score = S / (S + C + 1.0)
  Explicitly NOT a calibrated probability or AI confidence percentage.
"""
from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any

from app.models.investigation import Hypothesis
from app.services.probe_engine import NON_LOGIC_FAILURES, ProbeOutcome

SCORE_METHOD = (
    "Heuristic evidence score: S / (S + C + 1), where S = count of distinct supporting "
    "discriminating observations and C = count of distinct contradicting observations. "
    "Limitation: treats observations with equal weight and is NOT a calibrated probability "
    "or model confidence percentage."
)

VALID_HYPOTHESIS_STATUSES = {
    "PROPOSED",
    "PENDING",
    "TESTING",
    "SUPPORTED",
    "REJECTED",
    "INCONCLUSIVE",
    "CONFLICTING",
}

_STOP_WORDS = {
    "the", "and", "for", "with", "that", "this", "from", "into", "when", "where",
    "which", "incorrect", "wrong", "invalid", "error", "issue", "bug", "defect",
    "failure", "failed", "logic", "handling", "calculation", "calculating",
    "response", "endpoint", "request", "value", "values", "application", "service",
    "system", "code", "recent", "change", "changes", "may", "might", "could",
    "should", "cause", "caused", "causes", "returning", "returns", "returned",
    "during", "using", "being", "about", "there", "their", "have", "does", "not",
    "check", "checks", "test", "tests", "probe", "probes", "api", "data",
}

_DEPENDENCY_TERMS = (
    "database", "db timeout", "db pool", "db error", "db connection", "db.pool",
    "postgres", "sqlite", "mysql", "redis", "connection timeout", "connection pool",
    "connection refused", "cache fallback", "cached fallback", "dependency failure",
    "dependency timeout", "timeout logging", "external service", "upstream service",
)

_AVAILABILITY_TERMS = (
    "unavailable", "unavailability", "outage", "server down", "service down",
    "offline", "crash", "crashed", "503", "502", "504", "gateway", "unreachable",
    "cannot connect", "internal server error", "500 error", "http 500",
)

_VERSION_TERMS = (
    "version mismatch", "wrong version", "version field", "version endpoint",
    "incorrect version", "app version", "version metadata", "semantic version",
    "outdated version", "version response",
)

_FORMAT_TERMS = (
    "response format", "formatting", "serialization", "malformed json",
    "json structure", "response schema", "missing field", "missing key",
    "field name", "type mismatch", "content-type", "payload format",
)

_VALIDATION_TERMS = (
    "input validation", "negative quantity", "negative weight", "zero quantity",
    "zero weight", "negative value", "boundary validation", "validation error",
    "missing validation", "reject invalid", "invalid input", "422", "400 error",
)

_HEALTH_TERMS = (
    "health check", "health endpoint", "/health", "liveness", "readiness",
)


def compute_evidence_score(supporting_count: int, contradicting_count: int) -> float:
    s = max(0, supporting_count)
    c = max(0, contradicting_count)
    return round(s / (s + c + 1.0), 3)


def transition_hypothesis(
    hypothesis: Hypothesis,
    new_status: str,
    rationale: str,
    *,
    supporting: list[dict[str, Any]] | None = None,
    contradicting: list[dict[str, Any]] | None = None,
    experiment_outcomes: list[dict[str, Any]] | None = None,
    matrix_row: dict[str, Any] | None = None,
) -> None:
    if new_status not in VALID_HYPOTHESIS_STATUSES:
        raise ValueError(f"Invalid hypothesis status: {new_status}")

    sup = list(hypothesis.supporting_evidence or [])
    con = list(hypothesis.contradicting_evidence or [])
    out = list(hypothesis.experiment_outcomes or [])

    if supporting:
        existing = {x.get("ref") for x in sup if isinstance(x, dict)}
        for item in supporting:
            if item.get("ref") not in existing:
                sup.append(item)
                existing.add(item.get("ref"))
    if contradicting:
        existing = {x.get("ref") for x in con if isinstance(x, dict)}
        for item in contradicting:
            if item.get("ref") not in existing:
                con.append(item)
                existing.add(item.get("ref"))
    if experiment_outcomes:
        out.extend(experiment_outcomes)

    history = list(hypothesis.status_history or [])
    history.append({
        "from": hypothesis.status,
        "to": new_status,
        "rationale": rationale,
        "timestamp": datetime.now(timezone.utc).isoformat(),
    })

    hypothesis.supporting_evidence = sup
    hypothesis.contradicting_evidence = con
    hypothesis.experiment_outcomes = out
    if matrix_row is not None:
        hypothesis.evidence_matrix_row = matrix_row
    hypothesis.status = new_status
    hypothesis.decision_rationale = rationale
    hypothesis.evidence_score = compute_evidence_score(len(sup), len(con))
    hypothesis.score_method = SCORE_METHOD
    hypothesis.status_history = history


def _outcome_of(res: dict[str, Any]) -> str:
    if res.get("outcome"):
        return str(res["outcome"])
    return ProbeOutcome.PASS.value if res.get("status") == "PASS" else ProbeOutcome.ASSERTION_FAILED.value


def _hypothesis_text(h: Hypothesis) -> str:
    parts = [
        h.title or "",
        h.causal_claim or "",
        h.explanation or "",
        h.predicted_behavior or "",
        h.category or "",
    ]
    return " ".join(parts).lower()


def _extract_tokens(text: str) -> set[str]:
    raw = re.findall(r"[a-z][a-z0-9_]{2,}", text.lower())
    tokens: set[str] = set()
    for t in raw:
        if t in _STOP_WORDS:
            continue
        tokens.add(t)
        if "_" in t:
            for part in t.split("_"):
                if len(part) >= 3 and part not in _STOP_WORDS:
                    tokens.add(part)
    return tokens


def classify_mechanism(hypothesis: Hypothesis) -> str:
    """Determine the true causal mechanism from text + category combined.

    Never trusts the LLM's category string alone!
    """
    cat = (hypothesis.category or "").strip().lower()
    title_claim = f"{hypothesis.title or ''} {hypothesis.causal_claim or ''}".lower()
    full_text = _hypothesis_text(hypothesis)

    # 1. Dependency / DB / Timeout / Cache claims — ALWAYS catch even if mislabelled e.g. 'routing'
    if cat in ("database", "dependency", "caching", "logging") and any(t in full_text for t in _DEPENDENCY_TERMS):
        return "dependency"
    if any(t in title_claim for t in _DEPENDENCY_TERMS):
        return "dependency"
    if re.search(r"\b(db|database|sql|pool|cache|timeout)\b", title_claim):
        return "dependency"

    # 2. Availability / Outage / Crash claims
    if cat in ("api_availability", "availability", "outage") and any(t in full_text for t in _AVAILABILITY_TERMS + ("down", "reachable", "available")):
        return "availability"
    if any(t in title_claim for t in _AVAILABILITY_TERMS):
        return "availability"

    # 3. Health-check logic claims (only when title/claim specifically blames /health)
    if any(t in title_claim for t in _HEALTH_TERMS):
        return "health_logic"

    # 4. Version metadata mismatch claims
    if cat in ("version_management", "versioning", "version") or any(t in title_claim for t in _VERSION_TERMS):
        return "version_metadata"

    # 5. Response formatting / JSON schema claims
    if cat in ("response_formatting", "formatting", "serialization", "schema") or any(t in title_claim for t in _FORMAT_TERMS):
        return "response_format"

    # 6. Input / boundary validation claims
    if cat in ("validation", "input_validation") or any(t in title_claim for t in _VALIDATION_TERMS):
        return "validation"
    if re.search(r"\bvalidation\b", title_claim):
        return "validation"

    # 7. Routing / missing endpoint claims
    if cat in ("routing", "endpoint_config") or "endpoint" in title_claim and any(k in title_claim for k in ("missing", "not found", "404", "route", "path", "configured", "mismatch")):
        return "routing"

    # 8. Tax calculation claim
    if cat == "tax_calculation" or re.search(r"\btax\b", title_claim):
        return "tax_calculation"

    # 9. General business / calculation / rate / state logic
    return "business_logic"


def _is_dependency_error_log(log: dict[str, Any]) -> bool:
    msg = str(log.get("message", "")).lower()
    sev = str(log.get("severity", "")).lower()
    if sev not in ("error", "warning", "warn"):
        return False
    return any(
        term in msg
        for term in ("connection timeout", "database", "db error", "pool", "connection refused", "fallback to cached", "dependency failed")
    )


def _extract_diff_excerpt(diff_summary: str, target_tokens: set[str], max_lines: int = 12) -> str:
    if not diff_summary or not diff_summary.strip():
        return ""
    lines = diff_summary.splitlines()
    changed = [l for l in lines if l.startswith(("+", "-")) and not l.startswith(("+++", "---"))]
    if not changed:
        return ""
    if not target_tokens:
        return "\n".join(changed[:max_lines])
    matched = [l for l in changed if any(tok in l.lower() for tok in target_tokens)]
    if matched:
        return "\n".join(matched[:max_lines])
    return ""


def _extract_diff_symbols(diff_summary: str) -> set[str]:
    if not diff_summary:
        return set()
    added_or_removed = "\n".join(
        l[1:] for l in diff_summary.splitlines()
        if l.startswith(("+", "-")) and not l.startswith(("+++", "---"))
    )
    return _extract_tokens(added_or_removed)


def _failed_assertion_fields(res: dict[str, Any]) -> set[str]:
    fields: set[str] = set()
    for a in (res.get("assertion_details") or []):
        if isinstance(a, dict) and not a.get("passed"):
            f = str(a.get("field") or a.get("check") or "").split("(")[0].strip().lower()
            if f and f != "http_status":
                fields.add(f)
                fields.update(_extract_tokens(f))
    return fields


def _probe_payload_tokens(res: dict[str, Any]) -> set[str]:
    toks = set()
    payload = res.get("request_payload")
    if isinstance(payload, dict):
        for k, v in payload.items():
            toks.update(_extract_tokens(str(k)))
            if isinstance(v, (str, bool)):
                toks.update(_extract_tokens(str(v)))
    toks.update(_extract_tokens(str(res.get("probe_id", ""))))
    toks.update(_extract_tokens(str(res.get("name", ""))))
    toks.update(_extract_tokens(str(res.get("endpoint", ""))))
    return toks


def _latest_by_probe(probe_results: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    latest: dict[str, dict[str, Any]] = {}
    for r in probe_results:
        latest[r["probe_id"]] = r
    return latest


def _make_cell(
    probe: dict[str, Any] | None,
    status: str,
    rationale: str,
    *,
    git_diff_excerpt: str = "",
) -> dict[str, Any]:
    if probe is None:
        return {
            "status": "NOT_EXECUTED",
            "rationale": rationale,
            "probe_id": None,
            "probe_name": None,
            "endpoint": None,
            "http_method": None,
            "http_status": None,
            "outcome": None,
            "request_payload": None,
            "expected_summary": None,
            "actual_summary": None,
            "response_body": None,
            "assertion_details": [],
            "timestamp": None,
            "evidence_id": None,
            "evidence_ref": None,
            "git_diff_excerpt": git_diff_excerpt,
        }
    return {
        "status": status,  # SUPPORTING | CONTRADICTING | NEUTRAL | INCONCLUSIVE | NOT_EXECUTED
        "rationale": rationale,
        "probe_id": probe.get("probe_id"),
        "probe_name": probe.get("name"),
        "endpoint": probe.get("endpoint"),
        "http_method": probe.get("method"),
        "http_status": probe.get("http_status"),
        "outcome": _outcome_of(probe),
        "request_payload": probe.get("request_payload"),
        "expected_summary": probe.get("expected_summary"),
        "actual_summary": probe.get("actual_summary"),
        "response_body": probe.get("response_body"),
        "assertion_details": probe.get("assertion_details") or [],
        "timestamp": probe.get("timestamp") or datetime.now(timezone.utc).isoformat(),
        "evidence_id": probe.get("evidence_id"),
        "evidence_ref": f"probe:{probe.get('probe_id')}",
        "git_diff_excerpt": git_diff_excerpt,
    }


def evaluate_hypothesis_cell(
    mechanism: str,
    hyp_tokens: set[str],
    title_tokens: set[str],
    req_probes: set[str],
    probe: dict[str, Any],
    diff_summary: str,
    diff_symbols: set[str],
) -> tuple[str, str]:
    """Return (cell_verdict, rationale) for one (hypothesis, probe) intersection.

    Verdicts: SUPPORTING | CONTRADICTING | NEUTRAL | INCONCLUSIVE
    """
    pid = str(probe.get("probe_id", ""))
    out = _outcome_of(probe)
    role = str(probe.get("role", "diagnostic"))
    http = probe.get("http_status")
    body = probe.get("response_body")
    tags = {str(t).lower() for t in (probe.get("tags") or [])}
    ep = str(probe.get("endpoint", ""))
    payload_toks = _probe_payload_tokens(probe)
    failed_fields = _failed_assertion_fields(probe)

    # Unexpected 404 or transport failure: NEVER supports a business-logic hypothesis!
    if out == ProbeOutcome.ENDPOINT_NOT_FOUND.value:
        if mechanism == "routing":
            return "INCONCLUSIVE", f"{ep} returned HTTP 404 — confirms endpoint is absent on target app, not a code logic defect."
        return "INCONCLUSIVE", f"Unexpected HTTP 404 on {ep}; cannot support or refute a {mechanism} claim."

    if out in NON_LOGIC_FAILURES and mechanism != "availability":
        return "INCONCLUSIVE", f"Non-business error ({out}) on {ep}; insufficient to judge {mechanism} claim."

    # ── 1. Dependency / Database / Timeout / Caching claim ──
    if mechanism == "dependency":
        if isinstance(body, dict):
            if body.get("db_connected") is True:
                return "CONTRADICTING", f"{ep} returned HTTP {http} with db_connected=true."
            trace = body.get("request_trace")
            if isinstance(trace, dict) and trace.get("db_connected") is True and trace.get("cache_fallback_used") is False:
                return "CONTRADICTING", f"Request trace on {ep} proves db_connected=true and cache_fallback_used=false."
            if body.get("db_connected") is False or (isinstance(trace, dict) and trace.get("cache_fallback_used") is True):
                return "SUPPORTING", f"Live response on {ep} confirms dependency failure or cache fallback."
        if out == ProbeOutcome.CONNECTION_ERROR.value or out == ProbeOutcome.TIMEOUT.value:
            return "SUPPORTING", f"{ep} failed with {out}, consistent with dependency failure."
        if out == ProbeOutcome.PASS.value and (role == "logs" or pid in req_probes):
            if role == "logs":
                return "NEUTRAL", f"Diagnostic log endpoint {ep} returned log entries (logs are claims, not proof of failure)."
            return "CONTRADICTING", f"Linked probe {pid} succeeded with HTTP {http}."
        return "NEUTRAL", f"{pid} did not directly test dependency connectivity."

    # ── 2. Service Availability / Outage / Crash claim ──
    if mechanism == "availability":
        if out in (ProbeOutcome.CONNECTION_ERROR.value, ProbeOutcome.TIMEOUT.value) or (isinstance(http, int) and http >= 500):
            return "SUPPORTING", f"{ep} returned {out} (HTTP {http}), indicating unavailability."
        if isinstance(http, int) and 200 <= http < 300:
            return "CONTRADICTING", f"{ep} responded HTTP {http}; service is reachable and handling requests."
        return "NEUTRAL", f"{ep} returned HTTP {http} (application response, not an outage)."

    # ── 3. Health-check logic claim ──
    if mechanism == "health_logic":
        if role == "health" or ep == "/health":
            if out == ProbeOutcome.PASS.value:
                return "CONTRADICTING", f"Health endpoint {ep} returned HTTP {http} and passed all checks."
            if out == ProbeOutcome.ASSERTION_FAILED.value:
                return "SUPPORTING", f"Health endpoint {ep} failed assertions: {probe.get('actual_summary')}"
        return "NEUTRAL", f"Probe {pid} targets {ep}, not the health endpoint."

    # ── 4. Version metadata mismatch claim ──
    if mechanism == "version_metadata":
        if role == "metadata" or ep == "/version":
            if out == ProbeOutcome.PASS.value:
                return "CONTRADICTING", f"Version endpoint {ep} returned valid metadata (HTTP {http})."
            if out == ProbeOutcome.ASSERTION_FAILED.value:
                return "SUPPORTING", f"Version endpoint {ep} failed metadata assertions."
        if isinstance(body, dict) and "version" in body:
            return "NEUTRAL", f"{ep} returned version={body.get('version')}; no version assertion failed."
        return "NEUTRAL", f"Probe {pid} does not validate version metadata."

    # ── 5. Response formatting / schema claim ──
    if mechanism == "response_format":
        if out == ProbeOutcome.INVALID_RESPONSE.value:
            return "SUPPORTING", f"{ep} returned non-JSON or malformed response."
        if out == ProbeOutcome.ASSERTION_FAILED.value:
            missing = [a for a in (probe.get("assertion_details") or []) if not a.get("passed") and a.get("actual") == "<missing>"]
            if missing:
                return "SUPPORTING", f"Missing expected response field(s) on {ep}: {', '.join(str(m.get('field')) for m in missing)}."
            return "CONTRADICTING", f"{ep} returned valid JSON with all expected keys present; failure is a value mismatch, not formatting."
        if out == ProbeOutcome.PASS.value and isinstance(body, dict):
            return "CONTRADICTING", f"{ep} returned valid formatted JSON matching schema assertions."
        return "NEUTRAL", f"{pid} did not exercise JSON schema/formatting defects."

    # ── 6. Input / boundary validation claim ──
    if mechanism == "validation":
        expects_err = isinstance(probe.get("expected_summary"), str) and any(c in probe["expected_summary"] for c in ("400", "422"))
        is_val_probe = "validation" in tags or expects_err or any(k in pid for k in ("neg", "zero", "invalid", "boundary"))
        if is_val_probe:
            if out == ProbeOutcome.ASSERTION_FAILED.value:
                return "SUPPORTING", f"Validation probe {pid} failed: {probe.get('actual_summary')}"
            if out == ProbeOutcome.PASS.value:
                return "CONTRADICTING", f"Validation probe {pid} passed (HTTP {http}); input validation behaved correctly."
        return "NEUTRAL", f"Probe {pid} tests normal business path rather than invalid-input validation."

    # ── 7. Tax calculation claim ──
    if mechanism == "tax_calculation":
        if isinstance(body, dict) and isinstance(body.get("taxable_amount"), (int, float)) and isinstance(body.get("tax"), (int, float)):
            expected_tax = round(body["taxable_amount"] * 0.08, 2)
            if abs(body["tax"] - expected_tax) <= 0.02:
                return "CONTRADICTING", f"Tax ({body['tax']}) matches 8% of taxable_amount ({body['taxable_amount']})."
            return "SUPPORTING", f"Tax ({body['tax']}) diverges from expected 8% of taxable_amount ({body['taxable_amount']})."
        return "NEUTRAL", f"{pid} response does not expose taxable_amount/tax fields."

    # ── 8. Routing / endpoint config claim ──
    if mechanism == "routing":
        if isinstance(http, int) and 200 <= http < 300:
            return "CONTRADICTING", f"Route {ep} exists and responded HTTP {http}."
        return "NEUTRAL", f"Route {ep} returned HTTP {http}."

    # ── 9. Specific Business Logic / Calculation / Rate claim ──
    # NEVER treat every passing/failing probe as blindly supporting every logic hypothesis!
    if role in ("health", "metadata", "logs"):
        return "NEUTRAL", f"{pid} ({role}) checks runtime metadata, not business calculation logic."

    # Check if this probe is a validation probe rather than a logic probe
    is_val = "validation" in tags or (isinstance(probe.get("expected_summary"), str) and any(c in probe["expected_summary"] for c in ("400", "422")))
    if is_val:
        return "NEUTRAL", f"{pid} checks input validation, not calculation logic."

    field_overlap = hyp_tokens.intersection(failed_fields)
    title_payload_overlap = title_tokens.intersection(payload_toks)
    # Check modifier specificity: e.g. hypothesis mentions "express" vs probe payload has express=false/true
    bool_modifiers = {}
    if isinstance(probe.get("request_payload"), dict):
        for k, v in probe["request_payload"].items():
            if isinstance(v, bool):
                bool_modifiers[k.lower()] = v
            elif isinstance(v, str) and v.strip():
                bool_modifiers[f"{k.lower()}:{v.lower()}"] = True

    if out == ProbeOutcome.ASSERTION_FAILED.value:
        # Check contradicting boolean flag (e.g. hypothesis says "express surcharge" but probe ran with express=false)
        for mod_k, mod_v in bool_modifiers.items():
            if ":" not in mod_k and mod_k in title_tokens and mod_v is False:
                return "NEUTRAL", f"{pid} failed with {mod_k}=false, so it does not confirm a {mod_k}-specific defect."
        diff_overlap = title_tokens.intersection(diff_symbols)
        summary_overlap = title_tokens.intersection(_extract_tokens(str(probe.get("actual_summary", "")))) if not failed_fields else set()
        if field_overlap or title_payload_overlap or diff_overlap or summary_overlap or pid in req_probes:
            if diff_overlap or field_overlap or title_payload_overlap or summary_overlap:
                evidence_bits = []
                if field_overlap:
                    evidence_bits.append(f"failed field(s): {', '.join(sorted(field_overlap)[:3])}")
                if title_payload_overlap:
                    evidence_bits.append(f"input match: {', '.join(sorted(title_payload_overlap)[:3])}")
                if diff_overlap:
                    evidence_bits.append(f"diff symbol(s): {', '.join(sorted(diff_overlap)[:3])}")
                if summary_overlap:
                    evidence_bits.append(f"symptom match: {', '.join(sorted(summary_overlap)[:3])}")
                return "SUPPORTING", f"{pid} assertion failed ({'; '.join(evidence_bits)})."
            return "INCONCLUSIVE", f"{pid} failed ({probe.get('actual_summary')}), but does not specifically isolate this hypothesis."
        return "NEUTRAL", f"{pid} failed on fields ({', '.join(sorted(failed_fields)[:3]) or 'other'}) unrelated to this hypothesis."

    if out == ProbeOutcome.PASS.value:
        # A passing baseline probe contradicts a hypothesis blaming an active factor in that probe!
        for mod_k, mod_v in bool_modifiers.items():
            if ":" not in mod_k and mod_k in title_tokens and mod_v is True:
                return "CONTRADICTING", f"{pid} passed with {mod_k}=true, contradicting a defect in {mod_k} handling."
        # If the hypothesis blames a base/standard/regular calculation (not a flag like express/promo/weekend)
        # and a baseline probe without special modifiers passed:
        if any(k in title_tokens for k in ("base", "standard", "subtotal", "regular")) and all(v is False for k, v in bool_modifiers.items() if ":" not in k):
            if pid in req_probes or field_overlap or any(k in payload_toks for k in ("standard", "no_discount", "base", "weekday")):
                return "CONTRADICTING", f"Baseline probe {pid} passed (HTTP {http}), contradicting a base/standard calculation defect."
        # Direct mode mismatch (e.g. "no_discount" passed when hypothesis blames "discount" -> neutral, NOT contradicting)
        if "no_discount" in pid or "standard" in pid:
            if any(k in title_tokens for k in ("discount", "promo", "express", "surcharge", "weekend", "coupon")):
                return "NEUTRAL", f"Baseline probe {pid} passed without activating the suspected modifier."
        if pid in req_probes and title_payload_overlap:
            return "CONTRADICTING", f"Linked probe {pid} passed (HTTP {http}) while exercising matching inputs."
        return "NEUTRAL", f"{pid} passed (HTTP {http}) without isolating this specific cause."

    return "NEUTRAL", f"{pid} outcome ({out}) is neutral for this hypothesis."


def evaluate_hypothesis_against_probes(
    hypothesis: Hypothesis,
    probe_results: list[dict[str, Any]],
    diff_summary: str,
    runtime_logs: list[dict[str, Any]],
) -> tuple[str, list[dict[str, Any]], list[dict[str, Any]], str]:
    """Evaluate a single hypothesis against executed probes, logs, and Git diff.

    Populates hypothesis.evidence_matrix_row with full cell inspection metadata.
    """
    mechanism = classify_mechanism(hypothesis)
    full_text = _hypothesis_text(hypothesis)
    hyp_tokens = _extract_tokens(full_text)
    title_tokens = _extract_tokens(f"{hypothesis.title or ''} {hypothesis.causal_claim or ''}")
    req_probes = set(hypothesis.required_experiments or [])
    diff_symbols = _extract_diff_symbols(diff_summary)
    diff_excerpt = _extract_diff_excerpt(diff_summary, title_tokens or hyp_tokens)

    latest = _latest_by_probe(probe_results)
    supporting: list[dict[str, Any]] = []
    contradicting: list[dict[str, Any]] = []
    matrix_row: dict[str, Any] = {}

    non_logic_failures = [r for r in probe_results if _outcome_of(r) in NON_LOGIC_FAILURES]
    logic_failures = [r for r in probe_results if _outcome_of(r) == ProbeOutcome.ASSERTION_FAILED.value]

    # Dependency logs act as a supporting signal (NOT executable proof alone)
    dep_logs = [l for l in runtime_logs if _is_dependency_error_log(l)] if mechanism == "dependency" else []
    if dep_logs:
        supporting.append({
            "ref": "log:runtime_dependency_warning",
            "summary": f"Runtime logs contain {len(dep_logs)} dependency/timeout warning(s) (unverified claim).",
        })

    # Evaluate every distinct executed probe into the evidence matrix row
    for pid, probe in latest.items():
        verdict, cell_reason = evaluate_hypothesis_cell(
            mechanism, hyp_tokens, title_tokens, req_probes, probe, diff_summary, diff_symbols
        )
        matrix_row[pid] = _make_cell(probe, verdict, cell_reason, git_diff_excerpt=diff_excerpt)
        if verdict == "SUPPORTING":
            supporting.append({"ref": f"probe:{pid}", "summary": cell_reason})
        elif verdict == "CONTRADICTING":
            contradicting.append({"ref": f"probe:{pid}", "summary": cell_reason})

    # Record requested probes that were never executed
    for pid in req_probes:
        if pid not in latest:
            matrix_row[pid] = _make_cell(None, "NOT_EXECUTED", f"Requested experiment '{pid}' was not executed.")

    # Diff corroboration ONLY for business_logic when paired with executable SUPPORTING evidence
    # and matching symbols in the actual Git diff
    diff_symbol_hits = sorted(title_tokens.intersection(diff_symbols))
    if mechanism == "business_logic" and supporting and diff_symbol_hits:
        supporting.append({
            "ref": "git:diff",
            "summary": f"Git diff modifies symbol(s) matching hypothesis: {', '.join(diff_symbol_hits[:4])}.",
        })

    hypothesis.evidence_matrix_row = matrix_row

    # ── Deterministic Verdict Rules (No false SUPPORTED!) ──
    if mechanism == "dependency" and dep_logs and contradicting:
        # Unverified log warning conflicts with live executable db_connected/trace proof.
        # Kept CONFLICTING here so conflict_engine executes independent re-execution and transitions to REJECTED.
        return (
            "CONFLICTING",
            supporting,
            contradicting,
            f"Conflicting evidence: runtime log warns of dependency failure, but {len(contradicting)} live executable check(s) show healthy connectivity.",
        )

    if not supporting and not contradicting:
        if non_logic_failures and not logic_failures:
            return (
                "INCONCLUSIVE",
                supporting,
                contradicting,
                "Evidence is inconclusive: probes failed with non-business errors "
                f"({', '.join(sorted({_outcome_of(r) for r in non_logic_failures}))}). "
                "Provide a declarative probe matching the target application's real endpoints.",
            )
        return (
            "INCONCLUSIVE",
            supporting,
            contradicting,
            f"No discriminating executable evidence linked to this {mechanism} hypothesis.",
        )

    if contradicting and not supporting:
        return "REJECTED", supporting, contradicting, f"Refuted by {len(contradicting)} direct executable observation(s)."

    if supporting and contradicting:
        return (
            "CONFLICTING",
            supporting,
            contradicting,
            f"Conflicting evidence: {len(supporting)} supporting vs {len(contradicting)} contradicting observation(s).",
        )

    # Strict check for business_logic: do NOT mark SUPPORTED purely from an ambiguous symptom!
    # Require at least ONE specific discriminating match (diff symbol hit OR failed-assertion field/payload specificity).
    if mechanism == "business_logic":
        has_diff_corrob = any(s.get("ref") == "git:diff" for s in supporting)
        sup_probe_ids = [s["ref"].split(":", 1)[1] for s in supporting if str(s.get("ref", "")).startswith("probe:")]
        specific_match = any(
            ("input match:" in str(s.get("summary", "")) or "diff symbol(s):" in str(s.get("summary", "")))
            for s in supporting
        )
        if not has_diff_corrob and not specific_match and len(sup_probe_ids) == 1:
            return (
                "INCONCLUSIVE",
                supporting,
                contradicting,
                "Reproduction failure confirms the symptom exists, but lacks discriminating "
                "probe or Git-diff evidence isolating this specific causal mechanism.",
            )

    return (
        "SUPPORTED",
        supporting,
        contradicting,
        f"Supported by {len(supporting)} discriminating observation(s) with zero contradictions.",
    )


def refine_overlapping_hypotheses(
    hypotheses: list[Hypothesis],
    diff_summary: str,
) -> list[str]:
    """Cross-hypothesis discrimination check (Phase 6A).

    Prevents marking 3–4 vague/overlapping business-logic hypotheses all SUPPORTED
    from the exact same single failed reproduction probe. Retains SUPPORTED only
    for hypotheses uniquely backed by discriminating evidence (e.g. Git diff symbol
    overlap or distinct probe failures); demotes indistinguishable ties to INCONCLUSIVE.
    """
    notes: list[str] = []
    supported_logic = [
        h for h in hypotheses
        if h.status == "SUPPORTED" and classify_mechanism(h) == "business_logic"
    ]
    if len(supported_logic) <= 1:
        return notes

    diff_symbols = _extract_diff_symbols(diff_summary)

    # Group by identical supporting probe sets
    def probe_sig(h: Hypothesis) -> tuple[str, ...]:
        return tuple(sorted(
            s.get("ref", "") for s in (h.supporting_evidence or [])
            if str(s.get("ref", "")).startswith("probe:")
        ))

    groups: dict[tuple[str, ...], list[Hypothesis]] = {}
    for h in supported_logic:
        groups.setdefault(probe_sig(h), []).append(h)

    for sig, group in groups.items():
        if len(group) <= 1 or not sig:
            continue
        # Rank strictly by discriminating Git diff symbol hits + non-generic specificity
        scored: list[tuple[int, Hypothesis]] = []
        for h in group:
            t_toks = _extract_tokens(f"{h.title or ''} {h.causal_claim or ''}")
            diff_hits = len(t_toks.intersection(diff_symbols))
            has_git_ref = any(s.get("ref") == "git:diff" for s in (h.supporting_evidence or []))
            scored.append((diff_hits * 10 + (1 if has_git_ref else 0), h))
        scored.sort(key=lambda x: x[0], reverse=True)
        top_score = scored[0][0]
        top_ties = [h for sc, h in scored if sc == top_score]

        if top_score > 0 and len(top_ties) == 1:
            winner = top_ties[0]
            for sc, h in scored[1:]:
                transition_hypothesis(
                    h,
                    "INCONCLUSIVE",
                    (
                        f"Shares identical failing probe(s) with {winner.code} ({winner.title}), "
                        f"which has stronger Git-diff symbol corroboration. Additional discriminating "
                        f"tests are required to separate this hypothesis."
                    ),
                )
                notes.append(f"Demoted overlapping {h.code} to INCONCLUSIVE in favor of {winner.code}.")
        elif top_score == 0 or len(top_ties) > 1:
            # Cannot distinguish them with current probes -> mark all tied overlapping ones INCONCLUSIVE!
            codes = ", ".join(h.code for h in top_ties)
            for sc, h in scored:
                if sc == top_score:
                    transition_hypothesis(
                        h,
                        "INCONCLUSIVE",
                        (
                            f"Multiple competing hypotheses ({codes}) match the exact same failing probe(s) "
                            f"without discriminating evidence separating them. Add targeted baseline/isolated probes."
                        ),
                    )
            notes.append(f"Marked tied overlapping hypotheses ({codes}) INCONCLUSIVE due to insufficient discrimination.")

    return notes


def build_evidence_matrix(
    hypotheses: list[Hypothesis],
    test_results: list[Any],
) -> dict[str, Any]:
    """Assemble a clean Hypothesis-vs-Experiment matrix for UI & report rendering."""
    # Deduplicate columns by probe_id using latest primary/experiment run (not candidate reruns)
    col_map: dict[str, dict[str, Any]] = {}
    for tr in test_results:
        phase = getattr(tr, "phase", None) or (tr.get("phase") if isinstance(tr, dict) else "")
        if phase in ("candidate_verification", "post_recovery"):
            continue
        pid = getattr(tr, "probe_id", None) or tr.get("probe_id")
        if not pid:
            continue
        col_map[pid] = {
            "probe_id": pid,
            "name": getattr(tr, "name", None) or tr.get("name") or pid,
            "method": getattr(tr, "http_method", None) or tr.get("http_method") or "GET",
            "endpoint": getattr(tr, "endpoint", None) or tr.get("endpoint") or "",
            "http_status": getattr(tr, "http_status", None) if not isinstance(tr, dict) else tr.get("http_status"),
            "outcome": (getattr(tr, "outcome", None) or getattr(tr, "status", None))
            if not isinstance(tr, dict) else (tr.get("outcome") or tr.get("status")),
            "phase": phase,
        }

    # Include any probes referenced in rows that weren't executed
    for h in hypotheses:
        row = h.evidence_matrix_row or {}
        for pid, cell in row.items():
            if pid not in col_map:
                col_map[pid] = {
                    "probe_id": pid,
                    "name": (cell or {}).get("probe_name") or pid,
                    "method": (cell or {}).get("http_method") or "—",
                    "endpoint": (cell or {}).get("endpoint") or "",
                    "http_status": (cell or {}).get("http_status"),
                    "outcome": "NOT_EXECUTED",
                    "phase": "planned",
                }

    columns = list(col_map.values())
    rows = []
    for h in hypotheses:
        row_data = h.evidence_matrix_row or {}
        cells = {}
        for col in columns:
            pid = col["probe_id"]
            if pid in row_data:
                cells[pid] = row_data[pid]
            else:
                cells[pid] = _make_cell(None, "NOT_EXECUTED", f"Probe '{pid}' was not evaluated for {h.code}.")
        rows.append({
            "hypothesis_id": h.id,
            "code": h.code,
            "title": h.title,
            "causal_claim": h.causal_claim or h.explanation,
            "mechanism": classify_mechanism(h),
            "status": h.status,
            "evidence_score": h.evidence_score,
            "cells": cells,
        })

    return {
        "columns": columns,
        "rows": rows,
        "score_disclaimer": (
            "Heuristic evidence score S / (S + C + 1) — NOT a calibrated probability or AI confidence score."
        ),
    }
