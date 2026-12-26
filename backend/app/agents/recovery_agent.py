"""Agent 5 — Recovery Agent.

Reviews candidate version verification results and produces a structured recommendation.
SECURITY INVARIANT: LLM recommendations NEVER directly authorize or execute rollback.
Deterministic gate logic in rollback_engine.py enforces regression checks and human approval.
"""
from __future__ import annotations

import json
import time
from typing import Any

from app.agents.base import AgentRunEnvelope, invoke_structured_agent
from app.ai.base import AIProvider
from app.schemas.agents import RecoveryRecommendationOutput

AGENT_NAME = "recovery_agent"
AGENT_ROLE = "Safe Recovery & Regression Gate Advisor"
PERMITTED_TOOLS = ["git_history.read", "candidate_results.read", "regression_matrix.read"]

SYSTEM_PROMPT = """You are the ResolveQ Recovery Agent.
Evaluate the verified test results of a previous Git commit candidate and recommend whether
human operators should approve a rollback, block it, or escalate for human review.

HARD SAFETY POLICY (cannot be overridden):
- Recommend "RECOMMEND_ROLLBACK" ONLY when repro_fixed=true AND health_ok=true AND regression_failed==0.
- If regression_failed > 0, you MUST recommend "BLOCK_ROLLBACK".
- Your output is advisory only; deterministic code and human approval enforce execution.
- Respond ONLY with valid JSON:
  {
    "recommended_action": "RECOMMEND_ROLLBACK" | "BLOCK_ROLLBACK" | "HUMAN_REVIEW" | "NO_RECOVERY_NEEDED",
    "rationale": "concise factual rationale referencing exact counts",
    "risk_notes": ["note 1"]
  }
"""


async def run_recovery_agent(
    provider: AIProvider | None,
    *,
    current_commit: str,
    candidate_commit: str,
    repro_fixed: bool,
    health_ok: bool,
    regression_passed: int,
    regression_failed: int,
    regression_total: int,
    new_regressions: list[dict[str, Any]],
) -> AgentRunEnvelope:
    t0 = time.monotonic()
    deterministic_gate_action = (
        "RECOMMEND_ROLLBACK"
        if (repro_fixed and health_ok and regression_failed == 0)
        else ("BLOCK_ROLLBACK" if regression_failed > 0 else "HUMAN_REVIEW")
    )

    user_prompt = json.dumps({
        "current_faulty_commit": current_commit,
        "candidate_commit": candidate_commit,
        "repro_fixed": repro_fixed,
        "health_ok": health_ok,
        "regression_passed": regression_passed,
        "regression_failed": regression_failed,
        "regression_total": regression_total,
        "new_regressions": new_regressions,
        "deterministic_gate_status": deterministic_gate_action,
    }, indent=2)

    parsed, tel = await invoke_structured_agent(
        provider,
        system_prompt=SYSTEM_PROMPT,
        user_prompt=user_prompt,
        schema=RecoveryRecommendationOutput,
        temperature=0.1,
    )

    if parsed is not None:
        # Enforce deterministic hard safety override if LLM disagrees with failing regression gate
        final_action = parsed.recommended_action
        risk_notes = list(parsed.risk_notes)
        rationale_out = parsed.rationale
        if regression_failed > 0 and final_action == "RECOMMEND_ROLLBACK":
            final_action = "BLOCK_ROLLBACK"
            risk_notes.append("Deterministic safety gate overrode LLM recommendation due to failing regression tests.")
        if (not repro_fixed or not health_ok) and final_action == "RECOMMEND_ROLLBACK":
            final_action = "HUMAN_REVIEW"
            risk_notes.append("Deterministic safety gate overrode LLM recommendation: reproduction/health did not pass.")
        # Prevent misleading "may introduce new issues" wording when zero NEW regressions occurred!
        if not new_regressions and regression_failed > 0 and "new " in rationale_out.lower():
            rationale_out = (
                f"Candidate {candidate_commit[:10]} did not fix the current failure "
                f"({regression_passed}/{regression_total} passed; 0 newly introduced regressions — shared/pre-existing failure)."
            )
        output = {
            "recommended_action": final_action,
            "rationale": rationale_out,
            "risk_notes": risk_notes,
            "deterministic_gate_action": deterministic_gate_action,
        }
        status = "COMPLETED"
        summary = f"{final_action}: {rationale_out}"
    else:
        if deterministic_gate_action == "RECOMMEND_ROLLBACK":
            rationale = (
                f"Candidate {candidate_commit[:10]} fixes the incident and passes all "
                f"{regression_passed}/{regression_total} regression checks. Eligible for human approval."
            )
        elif deterministic_gate_action == "BLOCK_ROLLBACK":
            if new_regressions:
                rationale = (
                    f"Candidate {candidate_commit[:10]} introduces {len(new_regressions)} new regression(s) "
                    f"({regression_passed}/{regression_total} passed). Rollback deterministically blocked."
                )
            else:
                rationale = (
                    f"Candidate {candidate_commit[:10]} shares {regression_failed} pre-existing failure(s) "
                    f"(0 newly introduced regressions; {regression_passed}/{regression_total} passed). Rollback blocked."
                )
        else:
            rationale = "Candidate verification did not meet all safety criteria; human review required."
        output = {
            "recommended_action": deterministic_gate_action,
            "rationale": rationale,
            "risk_notes": [r.get("probe_id", "regression") for r in new_regressions],
            "deterministic_gate_action": deterministic_gate_action,
        }
        status = "DEGRADED"
        summary = f"{deterministic_gate_action} (LLM degraded: {tel.get('error')}): {rationale}"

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
