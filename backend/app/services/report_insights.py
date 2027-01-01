"""Deterministic Evidence Accuracy, Visual Recovery & Grounding Analytics (Iteration 2).

Pure functions operating strictly on recorded investigation bundle data (zero DB writes,
zero LLM calls, zero repository-specific hardcoding):
1. Evidence-based defect grouping (unique defects vs supporting findings)
2. Generic API / business-logic visual comparisons with field-level deltas
3. Safe, bounded side-by-side Git diff / source evidence parser
4. Deterministic grounding of AI-generated summaries against actual execution evidence
5. Honest screenshot provenance resolution (never guesses status for ambiguous historical PNGs)
6. Strict separation of initial investigation metrics vs post-recovery verification metrics
"""
from __future__ import annotations

import re
from typing import Any
from urllib.parse import urlparse

_HTTP_CODE_RE = re.compile(r"\bHTTP\s+(\d{3})\b", re.IGNORECASE)
_DIFF_FILE_RE = re.compile(r"^diff --git a/(.+?) b/(.+?)$")
_HUNK_RE = re.compile(r"^@@\s+-(\d+)(?:,(\d+))?\s+\+(\d+)(?:,(\d+))?\s+@@")
_DEFECT_WORDS_RE = re.compile(r"\b(is experiencing issues|experiencing failures|broken|buggy|defective|failing across)\b", re.IGNORECASE)
_CORRUPTION_RE = re.compile(r"\b(data corruption|corrupted database|database corruption|persistent corruption)\b", re.IGNORECASE)
_ARITH_MISMATCH_RE = re.compile(r"expected\s+(-?\d+(?:\.\d+)?)\s*,?\s*got\s+(-?\d+(?:\.\d+)?)", re.IGNORECASE)


def normalize_route_target(raw: str | None) -> str:
    """Strip scheme/host/port/query so 'http://127.0.0.1:8080/contact.html' == '/contact.html'."""
    s = str(raw or "").strip()
    if not s:
        return "/"
    if s.startswith(("http://", "https://")):
        try:
            p = urlparse(s)
            path = p.path or "/"
            return path.rstrip("/") or "/"
        except Exception:
            pass
    path = s.split("?", 1)[0].split("#", 1)[0].strip()
    if not path.startswith("/"):
        path = "/" + path
    return path.rstrip("/") or "/"


def _extract_http_code(text: str | None) -> int | None:
    m = _HTTP_CODE_RE.search(str(text or ""))
    return int(m.group(1)) if m else None


def _is_automation_error_test(t: dict[str, Any]) -> bool:
    st = str(t.get("status") or "").upper()
    out = str(t.get("outcome") or "").upper()
    return st in ("ERROR", "TIMEOUT", "CANCELLED") or out in ("ERROR", "TIMEOUT", "CANCELLED", "AUTOMATION_ERROR", "CONNECTION_ERROR")


# ---------------------------------------------------------------------------
# 1. Evidence-Based Unique Defect Grouping
# ---------------------------------------------------------------------------

def group_findings_into_defects(
    findings: list[dict[str, Any]],
    *,
    commit_sha: str | None = None,
) -> dict[str, Any]:
    """Group confirmed findings into unique underlying defects while preserving all raw findings.

    Two confirmed findings merge ONLY when they share:
    - same application revision (commit_sha)
    - same normalized route (origin stripped)
    - same HTTP method (or generic NAV/UI route error)
    - same failure signature: matching HTTP error status (e.g., 404 == 404), OR exact
      matching normalized assertion/defect signature.

    Unrelated defects on the same endpoint (e.g. HTTP 404 vs HTTP 500, or a calculation
    mismatch vs a missing-field error) remain strictly separate!
    """
    confirmed = [
        f for f in findings
        if str(f.get("verification_status") or "").upper() in ("CONFIRMED", "VERIFIED")
    ]
    groups: dict[tuple[str, ...], dict[str, Any]] = {}
    order: list[tuple[str, ...]] = []

    for f in confirmed:
        route = normalize_route_target(f.get("affected_target"))
        obs = str(f.get("observed_behavior") or "")
        title = str(f.get("title") or "Finding")
        cat = str(f.get("category") or "functional").upper()
        src = str(f.get("source") or "").lower()
        http_code = _extract_http_code(obs) or _extract_http_code(title)
        method = "UI/GET" if ("browser" in src or "nav" in cat.lower() or "route" in title.lower()) else str(f.get("http_method") or "HTTP").upper()

        # Derive fine-grained failure signature so unrelated defects on the same route never merge
        is_http_error_status = http_code is not None and http_code >= 400
        if is_http_error_status and (
            "navigation" in title.lower()
            or "route" in title.lower()
            or "http " in obs.lower()
            or cat in ("APPLICATION_DEFECT", "NAVIGATION_ERROR", "HTTP_ERROR")
        ):
            fail_sig = f"http_status:{http_code}"
        elif "broken local image" in title.lower():
            fail_sig = f"broken_image:{obs[:60].lower()}"
        else:
            # Extract explicit assertion field/mismatch when available
            norm_obs = re.sub(r"\s+", " ", obs.lower()).strip()[:90]
            fail_sig = f"cat:{cat}|obs:{norm_obs}"

        key = (str(commit_sha or ""), route, method, fail_sig)
        if key not in groups:
            order.append(key)
            # Clean readable title for grouped defect — never title a 2xx logic mismatch as "returned HTTP 200"!
            if fail_sig.startswith("http_status:") and is_http_error_status:
                clean_title = f"Route {route} returned HTTP {http_code}"
            elif http_code is not None and 200 <= http_code < 300:
                m_arith = re.search(
                    r"([A-Za-z_][A-Za-z0-9_.\[\]]*)(?:\s*\([a-z_]+\))?\s*:?\s*expected\s+([^,;\)]+?)\s*,?\s*(?:got|actual)\s+([^,;\)]+)",
                    obs,
                    re.IGNORECASE,
                )
                if m_arith:
                    fld_lbl = m_arith.group(1).replace("_", " ").strip()
                    exp_v = m_arith.group(2).strip().strip("'\"")
                    act_v = m_arith.group(3).strip().strip("'\"")
                    clean_title = f"Incorrect {route} response — {fld_lbl} expected {exp_v}, got {act_v}"
                else:
                    clean_obs = re.sub(r"\s+", " ", obs).strip()
                    if clean_obs and not clean_obs.lower().startswith("http "):
                        short_obs = clean_obs if len(clean_obs) <= 95 else clean_obs[:92].rstrip() + "…"
                        clean_title = f"Incorrect behaviour on {route} — {short_obs}"
                    elif title and not re.search(r"\bHTTP\s+2\d\d\b", title, re.IGNORECASE):
                        clean_title = title
                    else:
                        clean_title = f"Assertion mismatch on {route} (HTTP {http_code})"
            else:
                clean_title = title
            groups[key] = {
                "defect_id": f"DEF-{len(order):02d}",
                "title": clean_title,
                "route": route,
                "method": method,
                "http_status": http_code,
                "category": cat,
                "failure_signature": fail_sig,
                "severity": str(f.get("severity") or "medium").lower(),
                "commit_sha": commit_sha,
                "affected_file": f.get("affected_file"),
                "root_cause_status": f.get("root_cause_status"),
                "expected_behavior": f.get("expected_behavior") or "",
                "observed_behavior": obs,
                "functional_impact": f.get("functional_impact") or "",
                "reproduction_count": f.get("reproduction_count"),
                "reproduction_total": f.get("reproduction_total"),
                "supporting_findings": [f],
                "evidence_refs": list(dict.fromkeys(str(r) for r in (f.get("evidence_refs") or []))),
                "sources": [str(f.get("source") or "unknown")],
            }
        else:
            g = groups[key]
            g["supporting_findings"].append(f)
            # Prefer richer finding metadata (file/line, root_cause_status, severity)
            if not g["affected_file"] and f.get("affected_file"):
                g["affected_file"] = f["affected_file"]
            if not g["root_cause_status"] and f.get("root_cause_status"):
                g["root_cause_status"] = f["root_cause_status"]
            if str(f.get("severity") or "").lower() == "critical":
                g["severity"] = "critical"
            elif str(f.get("severity") or "").lower() == "high" and g["severity"] not in ("critical", "high"):
                g["severity"] = "high"
            existing_refs = set(g["evidence_refs"])
            for r in (f.get("evidence_refs") or []):
                sr = str(r)
                if sr not in existing_refs:
                    g["evidence_refs"].append(sr)
                    existing_refs.add(sr)
            src_name = str(f.get("source") or "unknown")
            if src_name not in g["sources"]:
                g["sources"].append(src_name)
            if len(obs) > len(g["observed_behavior"]):
                g["observed_behavior"] = obs

    defect_list = [groups[k] for k in order]
    return {
        "unique_defects": defect_list,
        "unique_defect_count": len(defect_list),
        "supporting_finding_count": len(confirmed),
        "grouped_duplicates_collapsed": max(0, len(confirmed) - len(defect_list)),
    }


# ---------------------------------------------------------------------------
# 2. Generic API & Business-Logic Visual Comparison
# ---------------------------------------------------------------------------

def _is_number(val: Any) -> bool:
    return isinstance(val, (int, float)) and not isinstance(val, bool)


def _infer_expected_from_assertions(details: list[dict[str, Any]] | None) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for d in (details or []):
        if not isinstance(d, dict):
            continue
        fld = str(d.get("field") or "").strip()
        op = str(d.get("op") or "").lower()
        if fld and fld != "http_status" and op in ("eq", "equals", "==", "") and d.get("expected") is not None:
            out[fld] = d["expected"]
    return out


def _flatten_scalars(d: Any, prefix: str = "") -> dict[str, Any]:
    out: dict[str, Any] = {}
    if not isinstance(d, dict):
        return out
    for k, v in d.items():
        if str(k).lower() in ("request_trace", "trace", "debug", "headers"):
            continue
        key = f"{prefix}.{k}" if prefix else str(k)
        if _is_number(v) or isinstance(v, (str, bool)) or v is None:
            out[key] = v
        elif isinstance(v, dict) and len(v) <= 6 and not prefix:
            out.update(_flatten_scalars(v, key))
    return out


def build_api_visual_comparisons(
    *,
    test_results: list[dict[str, Any]],
    candidates: list[dict[str, Any]],
    recovery_results: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Build generic visual before/candidate/restored comparison objects for API checks.

    Works for pricing, totals, discounts, inventory, bookings, validation errors, missing fields
    with zero repository-specific field hardcoding.
    """
    api_tests = [
        t for t in test_results
        if str(t.get("http_method") or "").upper() in ("GET", "POST", "PUT", "PATCH", "DELETE")
        and (t.get("response_body") is not None or t.get("request_payload") is not None)
    ]
    if not api_tests:
        return []

    restored_cand = next((c for c in candidates if str(c.get("status") or "").upper() == "ROLLBACK_SUCCESSFUL"), None)
    eligible_cand = next((c for c in candidates if c.get("eligible_for_approval")), None)
    primary_cand = restored_cand or eligible_cand or (candidates[0] if candidates else None)
    primary_cid = primary_cand.get("id") if primary_cand else None
    has_exec_recovery = bool(
        restored_cand and any(r.get("candidate_id") == restored_cand.get("id") and str(r.get("status") or "").upper() == "ROLLBACK_SUCCESSFUL" for r in recovery_results)
    )

    # Index latest result per (phase, probe_id)
    by_phase_probe: dict[tuple[str, str], dict[str, Any]] = {}
    for t in api_tests:
        ph = str(t.get("phase") or "")
        pid = str(t.get("probe_id") or "")
        cid = t.get("candidate_id")
        if ph in ("reproduction", "experiment"):
            # Prefer failed observation if any, otherwise latest
            prev = by_phase_probe.get(("before", pid))
            if prev is None or (prev.get("status") == "PASS" and t.get("status") != "PASS"):
                by_phase_probe[("before", pid)] = t
        elif ph == "candidate_verification" and (primary_cid is None or cid == primary_cid):
            by_phase_probe[("candidate", pid)] = t
        elif ph == "post_recovery" and (primary_cid is None or cid == primary_cid):
            by_phase_probe[("post_recovery", pid)] = t

    probe_ids = list(dict.fromkeys(pid for (_, pid) in by_phase_probe.keys()))
    # Sort failing probes first so the primary business-logic discrepancy leads the view
    probe_ids.sort(key=lambda p: (
        0 if (by_phase_probe.get(("before", p)) or {}).get("status") != "PASS" else 1,
        p,
    ))

    comparisons: list[dict[str, Any]] = []
    for pid in probe_ids:
        b = by_phase_probe.get(("before", pid))
        c = by_phase_probe.get(("candidate", pid))
        p = by_phase_probe.get(("post_recovery", pid))
        if not b and not c and not p:
            continue
        # Focus detailed visual cards on failing probes or probes with changed responses
        b_body = (b or {}).get("response_body") if isinstance((b or {}).get("response_body"), dict) else {}
        c_body = (c or {}).get("response_body") if isinstance((c or {}).get("response_body"), dict) else {}
        p_body = (p or {}).get("response_body") if isinstance((p or {}).get("response_body"), dict) else {}
        b_flat = _flatten_scalars(b_body)
        c_flat = _flatten_scalars(c_body)
        p_flat = _flatten_scalars(p_body)
        expected_map = _infer_expected_from_assertions((b or c or p or {}).get("assertion_details"))

        b_failed = bool(b and str(b.get("status") or "").upper() != "PASS")
        has_diff = bool(expected_map) or (b_flat != c_flat and bool(c_flat)) or (b_flat != p_flat and bool(p_flat))
        if not b_failed and not has_diff:
            continue

        all_fields = list(dict.fromkeys(list(expected_map.keys()) + list(b_flat.keys()) + list(c_flat.keys()) + list(p_flat.keys())))
        fields: list[dict[str, Any]] = []
        numeric_bars: list[dict[str, Any]] = []
        changed_or_failed: list[str] = []

        for fld in all_fields[:12]:
            exp_v = expected_map.get(fld)
            act_v = b_flat.get(fld)
            cand_v = c_flat.get(fld)
            post_v = p_flat.get(fld)
            mismatch = (exp_v is not None and act_v != exp_v) or (post_v is not None and act_v is not None and post_v != act_v) or (cand_v is not None and act_v is not None and cand_v != act_v)
            corrected = mismatch and (
                (post_v is not None and (exp_v is None or post_v == exp_v))
                or (cand_v is not None and (exp_v is None or cand_v == exp_v))
            )
            if mismatch:
                changed_or_failed.append(fld)
            fields.append({
                "field": fld,
                "expected": exp_v,
                "actual": act_v,
                "candidate": cand_v,
                "restored": post_v,
                "mismatch": mismatch,
                "corrected": corrected,
            })
            if mismatch and any(_is_number(x) for x in (exp_v, act_v, post_v, cand_v)):
                numeric_bars.append({
                    "field": fld,
                    "label": fld.replace("_", " ").title(),
                    "expected": exp_v if _is_number(exp_v) else None,
                    "actual": act_v if _is_number(act_v) else None,
                    "restored": post_v if _is_number(post_v) else (cand_v if _is_number(cand_v) else None),
                    "is_restored_verified": post_v is not None,
                })

        # Also infer initial scalar baseline cleanly from request + expected/actual when arithmetic difference is clear
        req_payload = (b or c or p or {}).get("request_payload") if isinstance((b or c or p or {}).get("request_payload"), dict) else {}
        ref = b or c or p or {}
        http_status_b = (b or {}).get("http_status")
        method = str(ref.get("http_method") or "GET").upper()
        endpoint = str(ref.get("endpoint") or "/")

        # Derive honest plain-English explanation from structured evidence
        explanation_parts: list[str] = []
        if b_failed and http_status_b and 200 <= int(http_status_b) < 300 and changed_or_failed:
            explanation_parts.append(
                f"The API responded with HTTP {http_status_b}, but returned incorrect value(s) for "
                + ", ".join(f.replace("_", " ") for f in changed_or_failed[:3]) + "."
            )
            for nb in numeric_bars[:2]:
                if nb["expected"] is not None and nb["actual"] is not None and nb["expected"] != 0:
                    ratio = nb["actual"] / nb["expected"]
                    if abs(ratio - 2.0) < 0.01:
                        explanation_parts.append(
                            f"Observed {nb['label'].lower()} ({nb['actual']}) was double the expected value ({nb['expected']})."
                        )
        elif b_failed:
            explanation_parts.append(
                f"{method} {endpoint} failed verification ({(b or {}).get('actual_summary') or 'assertion failed'})."
            )
        else:
            explanation_parts.append(f"{method} {endpoint} returned values matching recorded expectations.")

        if has_exec_recovery and p and str(p.get("status") or "").upper() == "PASS" and changed_or_failed:
            explanation_parts.append("The verified recovery restored the expected behaviour in post-recovery testing.")
        elif c and str(c.get("status") or "").upper() == "PASS" and changed_or_failed:
            explanation_parts.append("Candidate testing passed in an isolated sandbox (recovery not yet applied).")

        comparisons.append({
            "probe_id": pid,
            "name": str(ref.get("name") or pid),
            "method": method,
            "endpoint": endpoint,
            "request_payload": req_payload,
            "before_status": (b or {}).get("status"),
            "before_http": http_status_b,
            "before_outcome": (b or {}).get("outcome"),
            "before_summary": (b or {}).get("actual_summary"),
            "before_body": b_body,
            "candidate_status": (c or {}).get("status"),
            "candidate_http": (c or {}).get("http_status"),
            "candidate_body": c_body,
            "post_status": (p or {}).get("status"),
            "post_http": (p or {}).get("http_status"),
            "post_body": p_body,
            "expected_summary": (b or c or p or {}).get("expected_summary"),
            "fields": fields,
            "numeric_bars": numeric_bars,
            "has_exec_recovery": has_exec_recovery,
            "plain_explanation": " ".join(explanation_parts),
            "is_business_logic_mismatch": bool(b_failed and http_status_b and 200 <= int(http_status_b) < 300),
        })

    return comparisons


# ---------------------------------------------------------------------------
# 3. Safe Side-by-Side Source Code & Git Diff Parser
# ---------------------------------------------------------------------------

def build_source_code_evidence(
    *,
    inv: dict[str, Any],
    defect_groups: list[dict[str, Any]],
    candidates: list[dict[str, Any]],
    recovery_results: list[dict[str, Any]],
    max_lines_per_file: int = 80,
) -> list[dict[str, Any]]:
    """Parse genuine unified Git diffs into bounded side-by-side comparison hunks.

    Remember: git diff runs from candidate -> current_commit, so '-' lines are present
    in the EARLIER/CANDIDATE revision and '+' lines were added in the CURRENT faulty revision.
    We present CURRENT REVISION (lines removed in rollback) vs VERIFIED/CANDIDATE REVISION
    (restored lines) with explicit certainty classification. Never invents code lines.
    """
    selected_cands: list[dict[str, Any]] = []
    restored_cand = next((c for c in candidates if str(c.get("status") or "").upper() == "ROLLBACK_SUCCESSFUL"), None)
    if restored_cand:
        selected_cands.append(restored_cand)
    else:
        elig = next((c for c in candidates if c.get("eligible_for_approval")), None)
        if elig:
            selected_cands.append(elig)
        elif candidates:
            selected_cands.append(candidates[0])

    # Also include blocked candidate that caused a new regression for educational context if different
    blocked_with_reg = next(
        (c for c in candidates if c.get("new_regressions") and c.get("id") not in {s.get("id") for s in selected_cands}),
        None,
    )
    if blocked_with_reg:
        selected_cands.append(blocked_with_reg)

    entries: list[dict[str, Any]] = []
    has_supported_rc = any(
        str(d.get("root_cause_status") or "").upper() == "SUPPORTED_ROOT_CAUSE"
        for d in defect_groups
    )
    verified_file_hint = next((d.get("affected_file") for d in defect_groups if d.get("affected_file")), None)

    for cand in selected_cands:
        diff_text = str(cand.get("diff_summary") or "").strip()
        if not diff_text:
            continue
        is_restored = any(
            r.get("candidate_id") == cand.get("id") and str(r.get("status") or "").upper() == "ROLLBACK_SUCCESSFUL"
            for r in recovery_results
        )
        certainty = (
            "Verified behavioural correction" if is_restored
            else "Supported cause candidate" if (cand.get("eligible_for_approval") and has_supported_rc)
            else "Candidate revision difference" if cand.get("eligible_for_approval")
            else "Blocked candidate difference"
        )

        # Parse unified diff per file
        files: list[dict[str, Any]] = []
        cur_file: dict[str, Any] | None = None
        old_line = 0
        new_line = 0
        for raw_line in diff_text.splitlines():
            m_file = _DIFF_FILE_RE.match(raw_line)
            if m_file:
                if cur_file and cur_file["rows"]:
                    files.append(cur_file)
                cur_file = {
                    "file": m_file.group(2),
                    "rows": [],
                    "removed_count": 0,
                    "added_count": 0,
                }
                continue
            if cur_file is None:
                continue
            if raw_line.startswith(("index ", "--- ", "+++ ", "new file mode", "deleted file mode")):
                if raw_line.startswith("deleted file mode"):
                    cur_file["note"] = "File existed in earlier revision and was deleted in current revision."
                elif raw_line.startswith("new file mode"):
                    cur_file["note"] = "File was added in current revision (absent in earlier revision)."
                continue
            m_hunk = _HUNK_RE.match(raw_line)
            if m_hunk:
                old_line = int(m_hunk.group(1))
                new_line = int(m_hunk.group(3))
                continue
            if len(cur_file["rows"]) >= max_lines_per_file:
                cur_file["truncated"] = True
                continue
            # Remember: diff was computed (candidate -> current_commit):
            # '-' = line in EARLIER/CANDIDATE revision (restored when rolling back)
            # '+' = line in CURRENT revision (faulty/removed when rolling back)
            if raw_line.startswith("-"):
                cur_file["rows"].append({
                    "kind": "restored",
                    "cand_line": old_line,
                    "cand_code": raw_line[1:],
                    "curr_line": None,
                    "curr_code": "",
                })
                cur_file["added_count"] += 1
                old_line += 1
            elif raw_line.startswith("+"):
                cur_file["rows"].append({
                    "kind": "removed",
                    "cand_line": None,
                    "cand_code": "",
                    "curr_line": new_line,
                    "curr_code": raw_line[1:],
                })
                cur_file["removed_count"] += 1
                new_line += 1
            elif raw_line.startswith(" "):
                cur_file["rows"].append({
                    "kind": "context",
                    "cand_line": old_line,
                    "cand_code": raw_line[1:],
                    "curr_line": new_line,
                    "curr_code": raw_line[1:],
                })
                old_line += 1
                new_line += 1
        if cur_file and cur_file["rows"]:
            files.append(cur_file)

        if files:
            entries.append({
                "candidate_id": cand.get("id"),
                "candidate_short_sha": cand.get("candidate_short_sha") or str(cand.get("candidate_commit_sha") or "")[:10],
                "candidate_tag": cand.get("candidate_tag") or "",
                "current_short_sha": str(inv.get("current_commit_sha") or "")[:10],
                "status": cand.get("status"),
                "is_restored": is_restored,
                "certainty": certainty,
                "verified_file_hint": verified_file_hint,
                "files": files,
            })

    return entries


# ---------------------------------------------------------------------------
# 4. Ground AI Prose Against Deterministic Execution Evidence
# ---------------------------------------------------------------------------

def ground_ai_explanations(
    *,
    inv: dict[str, Any],
    agents: list[dict[str, Any]],
    hypotheses: list[dict[str, Any]],
    defect_groups: list[dict[str, Any]],
    api_comparisons: list[dict[str, Any]],
    req_cov: dict[str, Any],
    recovery_results: list[dict[str, Any]],
) -> dict[str, Any]:
    """Audit LLM-generated summaries against deterministic execution facts.

    Deterministic outcomes remain authoritative. Original LLM text is ALWAYS preserved
    for the technical audit section when a conflict/overclaim is detected.
    """
    notes: list[dict[str, str]] = []
    has_confirmed = len(defect_groups) > 0
    has_exec_recovery = any(str(r.get("status") or "").upper() == "ROLLBACK_SUCCESSFUL" for r in recovery_results)
    has_arith_mismatch = any(c.get("is_business_logic_mismatch") and c.get("numeric_bars") for c in api_comparisons)
    req_total = int(req_cov.get("total_requirements") or 0)
    req_ver = int(req_cov.get("verified_requirements") or req_cov.get("passed") or 0)

    for a in agents:
        if not a.get("used_real_llm"):
            continue
        raw = str(a.get("decision_summary") or "").strip()
        aname = str(a.get("agent_name") or "")
        if not raw:
            continue

        # Overclaim 1: LLM asserts "is experiencing issues" when ZERO defects were confirmed
        if not has_confirmed and _DEFECT_WORDS_RE.search(raw):
            notes.append({
                "agent_name": aname,
                "classification": "Possible explanation (overstated by model)",
                "issue": "The model wording suggests confirmed application issues, but deterministic tests confirmed zero defects.",
                "deterministic_replacement": (
                    f"No application defects were confirmed. "
                    + (
                        f"{req_ver}/{req_total} requirements were fully verified; remaining requirements need targeted assertions."
                        if req_total > 0 and req_ver < req_total
                        else "Generated hypotheses represent possible areas to inspect rather than verified bugs."
                    )
                ),
                "original_llm_text": raw,
            })

        # Overclaim 2: LLM asserts "inventory data corruption" / "database corruption" when evidence shows API calculation mismatch
        if has_arith_mismatch and _CORRUPTION_RE.search(raw):
            notes.append({
                "agent_name": aname,
                "classification": "Confirmed observation vs. overstated cause",
                "issue": "The model summary refers to 'data corruption', but recorded evidence demonstrates an incorrect API calculation response rather than persistent database corruption.",
                "deterministic_replacement": (
                    "Executable HTTP evidence confirmed an API calculation mismatch (returning incorrect numeric output with HTTP 200). "
                    "No separate persistent database corruption was demonstrated."
                    + (" The verified recovery restored the expected calculation output." if has_exec_recovery else "")
                ),
                "original_llm_text": raw,
            })

    # Build authoritative deterministic diagnosis summary override when needed
    diagnosis_raw = str(inv.get("diagnosis_summary") or "")
    diagnosis_overridden = False
    authoritative_diagnosis = diagnosis_raw
    if has_arith_mismatch and _CORRUPTION_RE.search(diagnosis_raw):
        diagnosis_overridden = True
        authoritative_diagnosis = (
            "Confirmed observation: the API returned HTTP 200 with an incorrect numeric calculation result. "
            "No persistent database corruption was established by the recorded evidence."
            + (" Verified recovery outcome: restored revision passed post-recovery verification." if has_exec_recovery else "")
        )
    elif not has_confirmed and _DEFECT_WORDS_RE.search(diagnosis_raw):
        diagnosis_overridden = True
        authoritative_diagnosis = "No functional defects were confirmed by deterministic execution."

    return {
        "has_conflicts": bool(notes) or diagnosis_overridden,
        "notes": notes,
        "diagnosis_overridden": diagnosis_overridden,
        "authoritative_diagnosis": authoritative_diagnosis,
        "original_diagnosis": diagnosis_raw if diagnosis_overridden else None,
        "classifications": [
            {"code": h.get("code"), "title": h.get("title"), "status": h.get("status"), "label": (
                "Supported hypothesis" if h.get("status") == "SUPPORTED"
                else "Rejected hypothesis" if h.get("status") == "REJECTED"
                else "Inconclusive hypothesis" if h.get("status") == "INCONCLUSIVE"
                else "Possible explanation"
            )}
            for h in hypotheses
        ],
    }


# ---------------------------------------------------------------------------
# 5. Honest Screenshot Provenance Resolver
# ---------------------------------------------------------------------------

def resolve_screenshot_provenance(
    ev: dict[str, Any],
    *,
    inv: dict[str, Any],
    tests: list[dict[str, Any]],
    candidates: list[dict[str, Any]],
    recovery_results: list[dict[str, Any]],
) -> dict[str, Any]:
    """Determine honest provenance, HTTP status, test status, and capture label for a PNG evidence item.

    CRITICAL safety rules:
    - Never blindly label discovery screenshots 'Passed' or 'Homepage'.
    - Cross-reference browser_map.pages by URL for legacy discovery screenshots.
    - When a legacy functional_tests screenshot lacks commit/phase provenance AND candidate/post-recovery
      runs also executed for this investigation (like Test 03), mark provenance AMBIGUOUS rather than
      falsely showing a restored working screenshot against a failed test!
    """
    meta = ev.get("metadata_json") if isinstance(ev.get("metadata_json"), dict) else {}
    phase = str(meta.get("execution_phase") or ev.get("phase") or "")
    title = str(ev.get("title") or "")
    rel_path = str(ev.get("rel_path") or "")
    bmap = inv.get("browser_map") if isinstance(inv.get("browser_map"), dict) else {}
    pages = bmap.get("pages") if isinstance(bmap.get("pages"), list) else []

    has_full_provenance = bool(meta.get("execution_phase") and (meta.get("captured_at") or meta.get("screenshot_type")))
    has_recovery_runs = bool(candidates or recovery_results)

    # Extract test_id from explicit metadata or filename/title pattern
    test_id = str(meta.get("test_id") or "").strip() or None
    if not test_id:
        m = re.match(r"^([A-Za-z0-9_-]{3,40}):\s*screenshot_", title)
        if m:
            test_id = m.group(1)
        else:
            fname = rel_path.rsplit("/", 1)[-1]
            m2 = re.match(r"^([A-Za-z0-9_-]+)_screenshot_([A-Za-z0-9_-]+)\.png$", fname)
            if m2:
                test_id = m2.group(1)

    # Find matching test_result strictly within matching phase/commit when available
    linked_test: dict[str, Any] | None = None
    if test_id:
        cand_id = meta.get("candidate_id")
        commit_sha = meta.get("commit_sha")
        for t in tests:
            if str(t.get("probe_id") or "") != test_id:
                continue
            if cand_id and str(t.get("candidate_id") or "") != str(cand_id):
                continue
            if commit_sha and t.get("commit_sha") and str(t.get("commit_sha")) != str(commit_sha):
                continue
            if phase == "post_recovery" and t.get("phase") != "post_recovery":
                continue
            if phase == "candidate_verification" and t.get("phase") != "candidate_verification":
                continue
            if phase == "functional_tests" and t.get("phase") in ("candidate_verification", "post_recovery"):
                continue
            linked_test = t
            break

    # Case A: Modern artifact with explicit provenance metadata
    if has_full_provenance:
        http_status = meta.get("http_status")
        page_url = str(meta.get("page_url") or "/")
        route = normalize_route_target(page_url)
        shot_type = str(meta.get("screenshot_type") or "")
        test_res = str(meta.get("test_result") or (linked_test or {}).get("status") or "OBSERVED").upper()
        commit_sha = meta.get("commit_sha") or (linked_test or {}).get("commit_sha") or inv.get("current_commit_sha")
        is_error_page = (http_status is not None and int(http_status) >= 400) or shot_type == "discovery_error"

        if phase == "post_recovery":
            category = "Recovery verification"
            capture_note = f"Genuine post-recovery verification screenshot (restored revision {str(commit_sha or '')[:8]})."
        elif phase == "candidate_verification":
            category = "Candidate verification"
            capture_note = f"Candidate sandbox preview (revision {str(commit_sha or '')[:8]}) — NOT yet deployed to production."
        elif phase == "reproduction":
            category = "Confirmed defects" if test_res == "FAIL" else "Successful functional tests"
            capture_note = "Captured during fresh-context incident reproduction replay."
        elif phase == "browser_discovery":
            category = "Confirmed defects" if is_error_page else "Application overview"
            capture_note = (
                f"Captured during browser discovery — server returned HTTP {http_status} on {route}."
                if is_error_page
                else f"Captured during browser discovery on {route} (not a functional pass/fail verdict)."
            )
        elif test_res == "FAIL" or is_error_page:
            category = "Confirmed defects"
            capture_note = "Captured at the end of the failing test execution (end-of-test state)."
        elif test_res in ("ERROR", "TIMEOUT", "CANCELLED"):
            category = "Automation errors"
            capture_note = "Captured when automation encountered an error or timeout."
        else:
            category = "Successful functional tests"
            capture_note = "Captured at the end of test execution (end-of-test state)."

        return {
            "provenance_reliable": True,
            "is_ambiguous": False,
            "category": category,
            "phase": phase,
            "test_id": test_id,
            "linked_test": linked_test,
            "route": route,
            "page_url": page_url,
            "http_status": http_status,
            "test_status": ("HTTP_ERROR" if is_error_page else "OBSERVED" if phase == "browser_discovery" else test_res),
            "commit_sha": commit_sha,
            "candidate_id": meta.get("candidate_id"),
            "captured_at": meta.get("captured_at") or ev.get("created_at"),
            "screenshot_type": shot_type,
            "capture_note": capture_note,
        }

    # Case B: Legacy browser_discovery screenshot -> cross-reference browser_map.pages by normalized URL
    if phase == "browser_discovery":
        page_url = str(meta.get("page_url") or "")
        route = normalize_route_target(page_url) if page_url else "/"
        matched_page = None
        for pg in pages:
            if not isinstance(pg, dict):
                continue
            pu = str(pg.get("url") or "")
            pf = str(pg.get("final_url") or "")
            if page_url and (pu == page_url or pf == page_url or normalize_route_target(pu) == route):
                matched_page = pg
                break
        http_status = matched_page.get("status") if matched_page else None
        nav_state = str(matched_page.get("navigation") or "").lower() if matched_page else ""
        is_error_page = (http_status is not None and int(http_status) >= 400) or nav_state in ("http_error", "failed", "timeout")

        if matched_page is None:
            return {
                "provenance_reliable": False,
                "is_ambiguous": True,
                "category": "Unclassified historical screenshots",
                "phase": phase,
                "test_id": None,
                "linked_test": None,
                "route": route,
                "page_url": page_url,
                "http_status": None,
                "test_status": "UNVERIFIED",
                "commit_sha": inv.get("current_commit_sha"),
                "candidate_id": None,
                "captured_at": ev.get("created_at"),
                "screenshot_type": "legacy_discovery",
                "capture_note": f"Historical discovery screenshot for {route}; page HTTP status unavailable in stored metadata.",
            }
        return {
            "provenance_reliable": True,
            "is_ambiguous": False,
            "category": "Confirmed defects" if is_error_page else "Application overview",
            "phase": phase,
            "test_id": None,
            "linked_test": None,
            "route": route,
            "page_url": page_url,
            "http_status": http_status,
            "test_status": f"HTTP {http_status}" if is_error_page and http_status else ("NAV_FAILED" if is_error_page else "OBSERVED"),
            "commit_sha": inv.get("current_commit_sha"),
            "candidate_id": None,
            "captured_at": matched_page.get("timestamp") or ev.get("created_at"),
            "screenshot_type": "discovery_error" if is_error_page else "discovery_overview",
            "capture_note": (
                f"Historical browser discovery capture — server responded with HTTP {http_status} on {route}."
                if is_error_page
                else f"Historical browser discovery capture of {route} (HTTP {http_status or 'unknown'}). Discovery presence is an observation, not a full functional pass."
            ),
        }

    # Case C: Legacy functional_tests screenshot WITHOUT provenance metadata
    # If candidate/post-recovery tests ALSO ran, legacy filename collisions could have overwritten initial captures!
    if has_recovery_runs:
        return {
            "provenance_reliable": False,
            "is_ambiguous": True,
            "category": "Unclassified historical screenshots",
            "phase": phase,
            "test_id": test_id,
            "linked_test": None,  # Do NOT falsely bind potentially overwritten PNG to the failed test!
            "route": (linked_test or {}).get("endpoint") or "/",
            "page_url": (linked_test or {}).get("endpoint") or "/",
            "http_status": None,
            "test_status": "UNVERIFIED",
            "commit_sha": None,
            "candidate_id": None,
            "captured_at": ev.get("created_at"),
            "screenshot_type": "legacy_ambiguous",
            "capture_note": (
                "Legacy capture lacks commit/phase provenance and this investigation also ran recovery/candidate checks "
                "using the same filename path. Original bytes are preserved, but this screenshot cannot be reliably "
                "attributed to the initial failing run or a specific candidate revision."
            ),
        }

    # Non-recovery legacy functional test run: still safe to associate with its test, honestly noting legacy end-of-test capture
    st_val = str((linked_test or {}).get("status") or "UNVERIFIED").upper()
    if linked_test and _is_automation_error_test(linked_test):
        cat = "Automation errors"
    elif linked_test and st_val != "PASS":
        cat = "Confirmed defects"
    elif linked_test and st_val == "PASS":
        cat = "Successful functional tests"
    else:
        cat = "Unclassified historical screenshots"

    return {
        "provenance_reliable": bool(linked_test),
        "is_ambiguous": not bool(linked_test),
        "category": cat,
        "phase": phase,
        "test_id": test_id,
        "linked_test": linked_test,
        "route": str((linked_test or {}).get("endpoint") or "/"),
        "page_url": str((linked_test or {}).get("endpoint") or "/"),
        "http_status": (linked_test or {}).get("http_status"),
        "test_status": st_val,
        "commit_sha": inv.get("current_commit_sha"),
        "candidate_id": None,
        "captured_at": ev.get("created_at"),
        "screenshot_type": "legacy_test_capture",
        "capture_note": "Captured at the end of test execution (end-of-test state — not necessarily the exact failure moment).",
    }


# ---------------------------------------------------------------------------
# 6. Separate Initial Investigation vs. Post-Recovery Verification Metrics
# ---------------------------------------------------------------------------

def separate_investigation_and_recovery_metrics(
    *,
    inv: dict[str, Any],
    tests: list[dict[str, Any]],
    defect_summary: dict[str, Any],
    evidence: list[dict[str, Any]],
    recovery_results: list[dict[str, Any]],
    approvals: list[dict[str, Any]],
) -> dict[str, Any]:
    """Strictly separate initial investigation counts from post-recovery verification counts."""
    init_tests = [t for t in tests if t.get("phase") not in ("candidate_verification", "post_recovery")]
    cand_tests = [t for t in tests if t.get("phase") == "candidate_verification"]
    post_tests = [t for t in tests if t.get("phase") == "post_recovery"]

    init_unique_ids = {str(t.get("probe_id") or t.get("name") or "") for t in init_tests if (t.get("probe_id") or t.get("name"))}
    init_passed = sum(1 for t in init_tests if str(t.get("status") or "").upper() == "PASS")
    init_auto_err = sum(1 for t in init_tests if _is_automation_error_test(t))
    init_failed = len(init_tests) - init_passed - init_auto_err
    failed_unique_checks = len({
        str(t.get("probe_id") or t.get("name") or "")
        for t in init_tests
        if str(t.get("status") or "").upper() != "PASS" and not _is_automation_error_test(t)
    })

    valid_ev = sum(1 for ev in evidence if (ev.get("integrity") or {}).get("valid"))
    latest_rec = recovery_results[0] if recovery_results else None
    latest_appr = approvals[0] if approvals else None
    has_successful_recovery = any(str(r.get("status") or "").upper() == "ROLLBACK_SUCCESSFUL" for r in recovery_results)

    post_section = None
    if latest_rec is not None:
        post_section = {
            "status": latest_rec.get("status"),
            "is_successful": has_successful_recovery,
            "previous_commit_sha": latest_rec.get("previous_commit_sha"),
            "restored_commit_sha": latest_rec.get("restored_commit_sha"),
            "health_ok": bool(latest_rec.get("post_health_ok")),
            "repro_fixed": bool(latest_rec.get("post_repro_fixed")),
            "checks_passed": int(latest_rec.get("post_regression_passed") or 0),
            "checks_total": int(latest_rec.get("post_regression_total") or len(post_tests)),
            "evidence_valid": valid_ev,
            "evidence_total": len(evidence),
            "approval_status": (latest_appr or {}).get("decision") or "NOT_RECORDED",
            "approver_name": (latest_appr or {}).get("approver_name"),
            "executed_at": latest_rec.get("executed_at"),
            "summary": latest_rec.get("summary"),
        }

    return {
        "initial": {
            "commit_sha": inv.get("current_commit_sha"),
            "unique_checks": len(init_unique_ids),
            "total_executions": len(init_tests),
            "passed_executions": init_passed,
            "failed_executions": init_failed,
            "failed_unique_checks": failed_unique_checks,
            "automation_errors": init_auto_err,
            "unique_confirmed_defects": defect_summary["unique_defect_count"],
            "supporting_findings": defect_summary["supporting_finding_count"],
            "reproduction_attempts": int(inv.get("reproduction_attempts") or 0),
            "reproduction_failures": int(inv.get("reproduction_failures") or 0),
            "reproduced": bool(inv.get("reproduced")),
        },
        "candidate_executions": len(cand_tests),
        "post_recovery": post_section,
        "has_successful_recovery": has_successful_recovery,
    }
