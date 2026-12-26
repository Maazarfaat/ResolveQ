"""Agent 3 — Generic Experiment Agent (Phase 5D).

Selects relevant validated experiments ONLY from the active target application's
available probe set. Zero hardcoded storefront probes appended.
"""
from __future__ import annotations

import json
import time
from typing import Any

from app.agents.base import AgentRunEnvelope, invoke_structured_agent
from app.ai.base import AIProvider
from app.schemas.agents import ExperimentSelectionOutput
from app.services.probe_engine import ProbeSpec

AGENT_NAME = "experiment_agent"
AGENT_ROLE = "Diagnostic Experiment Designer & Executor"
PERMITTED_TOOLS = ["active_probes.read", "sandbox.run_probe", "hypotheses.read"]

SYSTEM_PROMPT = """You are the ResolveQ Experiment Agent.
Select diagnostic probe IDs strictly from ALLOWED_PROBE_IDS to test every competing
hypothesis against executable evidence. Record why each probe was selected.

Respond ONLY with valid JSON:
  {
    "selected_probe_ids": ["probe_id_1", "probe_id_2"],
    "selection_reasons": {"probe_id_1": "why this discriminates hypotheses"},
    "rationale": "overall strategy"
  }
"""


async def run_experiment_agent(
    provider: AIProvider | None,
    *,
    hypotheses: list[dict[str, Any]],
    available_probes: dict[str, ProbeSpec],
) -> AgentRunEnvelope:
    t0 = time.monotonic()
    allowed = list(available_probes.keys())

    user_prompt = json.dumps({
        "hypotheses": [
            {
                "code": h.get("code"),
                "title": h.get("title"),
                "category": h.get("category"),
                "recommended_probe_ids": h.get("required_experiments", []),
            }
            for h in hypotheses
        ],
        "ALLOWED_PROBE_IDS": allowed,
        "probe_descriptions": {k: f"{v.method} {v.path} ({v.role}): {v.description}" for k, v in available_probes.items()},
    }, indent=2)

    parsed, tel = await invoke_structured_agent(
        provider,
        system_prompt=SYSTEM_PROMPT,
        user_prompt=user_prompt,
        schema=ExperimentSelectionOutput,
        temperature=0.1,
    )

    selected: list[str] = []
    reasons: dict[str, str] = {}
    if parsed is not None:
        selected = [pid for pid in parsed.selected_probe_ids if pid in available_probes]
        reasons = {k: v for k, v in parsed.selection_reasons.items() if k in available_probes}
        rationale = parsed.rationale
        status = "COMPLETED"
    else:
        rationale = f"Selected all active probes deterministically (LLM degraded: {tel.get('error')})."
        status = "DEGRADED"

    # Ensure every active profile/user probe (health, repro, regression, logs) runs for complete verification
    for pid, spec in available_probes.items():
        if spec.role in ("health", "reproduction", "regression", "logs") and pid not in selected:
            selected.append(pid)
            reasons.setdefault(pid, f"Required {spec.role} probe from active application profile.")

    summary = f"Selected {len(selected)} validated probe(s) for the target application."
    return AgentRunEnvelope(
        agent_name=AGENT_NAME,
        agent_role=AGENT_ROLE,
        status=status,
        used_real_llm=tel["used_real_llm"],
        model_used=tel["model_used"],
        permitted_tools=PERMITTED_TOOLS,
        output={"selected_probe_ids": selected, "selection_reasons": reasons, "rationale": rationale},
        decision_summary=summary,
        duration_ms=round((time.monotonic() - t0) * 1000, 1),
        prompt_tokens=tel["prompt_tokens"],
        output_tokens=tel["output_tokens"],
        error_message=tel.get("error"),
    )
