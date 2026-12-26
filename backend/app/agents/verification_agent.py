"""Agent 4 — Independent Verification Agent & Deterministic Audit (Phase 6C).

Performs independent verification across:
- Evidence relevance validation (rejects unrelated probes from influencing conclusions)
- Duplicate evidence detection
- Inconsistent repeated-result detection (flakiness)
- Evidence SHA-256 integrity validation
- Contradictory evidence detection summary
- Unsupported LLM conclusion prevention (never lets LLM declare SUPPORTED when
  deterministic evidence is INCONCLUSIVE, REJECTED, or CONFLICTING)
"""
from __future__ import annotations

import json
import time
from typing import Any

from app.agents.base import AgentRunEnvelope, invoke_structured_agent
from app.ai.base import AIProvider
from app.schemas.agents import VerificationAgentOutput
from app.services.probe_engine import NON_LOGIC_FAILURES, ProbeOutcome

AGENT_NAME = "verification_agent"
AGENT_ROLE = "Independent Evidence Auditor & Conflict Verifier"
PERMITTED_TOOLS = ["evidence.read", "evidence.verify_sha256", "test_results.read", "conflicts.read", "hypotheses.read"]

SYSTEM_PROMPT = """You are the ResolveQ Verification Agent.
Independently audit competing hypotheses against structured probe outcomes, evidence
matrix verdicts, and conflicts.

CRITICAL INTEGRITY RULES:
- Never blindly accept a hypothesis agent claim.
- A failed reproduction establishes that a symptom exists, NOT every proposed root cause.
- An ENDPOINT_NOT_FOUND (unexpected HTTP 404), TIMEOUT, or CONNECTION_ERROR is NOT proof of a business logic bug.
- If a hypothesis is marked INCONCLUSIVE or REJECTED deterministically, explain why and list what evidence is missing.
- Treat runtime logs as claims to verify against live executable results.
- Respond ONLY with valid JSON:
  {
    "decisions": [
      {"hypothesis_code": "H1", "verdict": "SUPPORTED|REJECTED|INCONCLUSIVE|CONFLICTING", "rationale": "evidence reason"}
    ],
    "diagnosis_summary": "concise factual diagnosis grounded strictly in executable outcomes",
    "unsupported_claims_flagged": ["refuted claim or misleading log"],
    "missing_evidence": ["what is needed if inconclusive"],
    "additional_probe_ids": []
  }
"""


def run_independent_verification_audit(
    *,
    hypotheses: list[dict[str, Any]],
    probe_results: list[dict[str, Any]],
    conflicts: list[dict[str, Any]],
    evidence_integrity_checks: list[dict[str, Any]],
    overlap_notes: list[str] | None = None,
) -> dict[str, Any]:
    """Deterministic independent audit run before accepting any diagnosis or recovery."""
    # 1. Duplicate evidence detection across identical (probe_id, phase/role, http_status, actual_summary)
    seen_obs: set[tuple[Any, ...]] = set()
    duplicates = 0
    unique_results: list[dict[str, Any]] = []
    for r in probe_results:
        key = (r.get("probe_id"), r.get("outcome") or r.get("status"), r.get("http_status"), str(r.get("actual_summary", ""))[:160])
        if key in seen_obs:
            duplicates += 1
        else:
            seen_obs.add(key)
            unique_results.append(r)

    # 2. Inconsistent outcome detection per probe_id
    outcomes_by_probe: dict[str, set[str]] = {}
    for r in probe_results:
        pid = str(r.get("probe_id", ""))
        if not pid:
            continue
        outcomes_by_probe.setdefault(pid, set()).add(str(r.get("outcome") or r.get("status")))
    inconsistent_probes = sorted(pid for pid, outs in outcomes_by_probe.items() if len(outs) > 1)

    # 3. Relevance validation — flag hypotheses with non-logic-only or zero relevant evidence
    irrelevant_evidence_warnings: list[str] = []
    for h in hypotheses:
        matrix = h.get("evidence_matrix_row") or {}
        neutral_count = sum(1 for c in matrix.values() if isinstance(c, dict) and c.get("status") == "NEUTRAL")
        sup_count = sum(1 for c in matrix.values() if isinstance(c, dict) and c.get("status") == "SUPPORTING")
        con_count = sum(1 for c in matrix.values() if isinstance(c, dict) and c.get("status") == "CONTRADICTING")
        if h.get("status") == "SUPPORTED" and sup_count == 0:
            irrelevant_evidence_warnings.append(
                f"{h.get('code')} marked SUPPORTED without any SUPPORTING probe cell."
            )
        if neutral_count > 0 and sup_count == 0 and con_count == 0:
            irrelevant_evidence_warnings.append(
                f"{h.get('code')} had {neutral_count} unrelated/neutral probe(s) excluded from its verdict."
            )

    # 4. Evidence SHA-256 integrity validation
    total_ev = len(evidence_integrity_checks)
    invalid_ev = [e for e in evidence_integrity_checks if not e.get("valid", True)]
    integrity_ok = len(invalid_ev) == 0

    # 5. Unresolved conflicts
    unresolved = [c for c in conflicts if c.get("resolution_status") not in ("RESOLVED",)]

    # 6. Non-logic failure check
    non_logic = sorted({
        str(r.get("outcome"))
        for r in probe_results
        if r.get("outcome") in NON_LOGIC_FAILURES
    })

    # 7. Can diagnosis be accepted?
    supported = [h for h in hypotheses if h.get("status") == "SUPPORTED"]
    has_material_conflict = any(
        c.get("impact") in ("HIGH", "CRITICAL") and c.get("resolution_status") != "RESOLVED"
        for c in conflicts
    )

    return {
        "evidence_integrity_ok": integrity_ok,
        "evidence_total": total_ev,
        "evidence_valid": total_ev - len(invalid_ev),
        "tampered_or_missing": [e.get("title") or e.get("rel_path") for e in invalid_ev],
        "duplicate_observations_filtered": duplicates,
        "unique_observations": len(unique_results),
        "inconsistent_probes": inconsistent_probes,
        "non_logic_failures": non_logic,
        "unresolved_conflict_count": len(unresolved),
        "has_material_unresolved_conflict": has_material_conflict,
        "supported_hypothesis_codes": [h.get("code") for h in supported],
        "relevance_warnings": irrelevant_evidence_warnings,
        "overlap_refinements": list(overlap_notes or []),
        "blocks_recovery_approval": (not integrity_ok) or has_material_conflict or bool(inconsistent_probes),
    }


async def run_verification_agent(
    provider: AIProvider | None,
    *,
    hypotheses: list[dict[str, Any]],
    probe_results: list[dict[str, Any]],
    conflicts: list[dict[str, Any]],
    reproduction_summary: str,
    verification_audit: dict[str, Any] | None = None,
) -> AgentRunEnvelope:
    t0 = time.monotonic()
    compact_probes = [
        {
            "probe_id": r["probe_id"],
            "outcome": r.get("outcome") or r.get("status"),
            "http_status": r.get("http_status"),
            "actual_summary": r.get("actual_summary"),
        }
        for r in probe_results[-15:]
    ]
    user_prompt = json.dumps({
        "reproduction_summary": reproduction_summary,
        "hypotheses": [
            {
                "code": h["code"],
                "title": h["title"],
                "deterministic_status": h["status"],
                "supporting_evidence": h.get("supporting_evidence", []),
                "contradicting_evidence": h.get("contradicting_evidence", []),
                "decision_rationale": h.get("decision_rationale"),
            }
            for h in hypotheses
        ],
        "probe_results": compact_probes,
        "detected_conflicts": conflicts,
        "independent_audit": verification_audit or {},
    }, indent=2)

    parsed, tel = await invoke_structured_agent(
        provider,
        system_prompt=SYSTEM_PROMPT,
        user_prompt=user_prompt,
        schema=VerificationAgentOutput,
        temperature=0.1,
    )

    supported = [h for h in hypotheses if h["status"] == "SUPPORTED"]
    det_by_code = {h["code"]: h for h in hypotheses}

    if parsed is not None:
        output = parsed.model_dump(mode="json")
        # Enforce deterministic verdicts — LLM cannot upgrade INCONCLUSIVE/REJECTED/CONFLICTING to SUPPORTED
        overrides: list[str] = []
        sanitized_decisions = []
        for item in output.get("decisions", []):
            code = item.get("hypothesis_code")
            det = det_by_code.get(code)
            if det and item.get("verdict") == "SUPPORTED" and det["status"] != "SUPPORTED":
                overrides.append(
                    f"Overrode unsupported LLM verdict for {code} (SUPPORTED → {det['status']})."
                )
                sanitized_decisions.append({
                    "hypothesis_code": code,
                    "verdict": det["status"],
                    "rationale": f"[Deterministic audit override] {det.get('decision_rationale', item.get('rationale', ''))}",
                })
            else:
                sanitized_decisions.append(item)
        output["decisions"] = sanitized_decisions
        if overrides:
            output["unsupported_claims_flagged"] = list(output.get("unsupported_claims_flagged") or []) + overrides
        if not supported and "inconclusive" not in str(output.get("diagnosis_summary", "")).lower():
            output["diagnosis_summary"] = (
                "INCONCLUSIVE — executable checks did not establish a supported root cause. "
                + str(output.get("diagnosis_summary", ""))
            )
        status = "COMPLETED"
        summary = output["diagnosis_summary"]
    else:
        if supported:
            codes = ", ".join(f"{h['code']} ({h['title']})" for h in supported)
            rejected_cnt = sum(1 for h in hypotheses if h["status"] == "REJECTED")
            inconc_cnt = sum(1 for h in hypotheses if h["status"] == "INCONCLUSIVE")
            diag = (
                f"Evidence supports {codes}. "
                f"{rejected_cnt} competing hypothesis(es) rejected, {inconc_cnt} inconclusive."
            )
        else:
            diag = "INCONCLUSIVE — insufficient decisive executable evidence to confirm a root cause."
        output = {
            "decisions": [
                {"hypothesis_code": h["code"], "verdict": h["status"], "rationale": h.get("decision_rationale", "")}
                for h in hypotheses
            ],
            "diagnosis_summary": diag,
            "unsupported_claims_flagged": [c.get("title", "") for c in conflicts],
            "missing_evidence": [] if supported else ["Discriminating diagnostic probe(s) matching the target application's affected behavior and baseline."],
            "additional_probe_ids": [],
        }
        status = "DEGRADED"
        summary = f"Deterministic verification completed: {diag}"

    if verification_audit:
        output["independent_audit"] = verification_audit
        if not verification_audit.get("evidence_integrity_ok", True):
            summary = f"INTEGRITY WARNING — {summary}"

    return AgentRunEnvelope(
        agent_name=AGENT_NAME,
        agent_role=AGENT_ROLE,
        status=status,
        used_real_llm=tel["used_real_llm"],
        model_used=tel["model_used"],
        permitted_tools=PERMITTED_TOOLS,
        output=output,
        decision_summary=summary,
        duration_ms=round((time.monotonic() - t0) * 1000, 1),
        prompt_tokens=tel["prompt_tokens"],
        output_tokens=tel["output_tokens"],
        error_message=tel.get("error"),
    )