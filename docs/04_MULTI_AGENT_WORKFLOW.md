# 04 — Multi-Agent Workflow

ResolveQ runs five distinct, schema-validated agents sequentially inside `InvestigationPipeline`. Every agent has its own system prompt, Pydantic input/output contract, permitted tool list, execution timing, token telemetry, and fallback path when Ollama is degraded.

```mermaid
sequenceDiagram
    participant P as Pipeline
    participant S as Docker Sandbox
    participant A1 as Reproduction Agent
    participant A2 as Hypothesis Agent
    participant A3 as Experiment Agent
    participant CE as Conflict & Hypothesis Engines
    participant A4 as Verification Agent
    participant RE as Rollback Engine
    participant A5 as Recovery Agent
    participant H as Human Operator

    P->>S: Create container, discover /openapi.json, check /health
    P->>A1: Incident + expected + routes + active probes
    A1-->>P: Selected reproduction probes
    P->>S: Replay up to 3x (structured ProbeOutcome)
    P->>A2: Repro results + Git diff + runtime logs
    A2-->>P: 2-5 competing hypotheses w/ causal claims
    P->>A3: Hypotheses + allowed probes
    A3-->>P: Diagnostic experiment selection
    P->>S: Execute validated probes
    P->>CE: Evaluate cells, refine overlaps, detect & re-execute conflicts
    P->>A4: Hypotheses + probes + conflicts + SHA-256 audit
    A4-->>P: Verified diagnosis (deterministic override prevents false SUPPORTED)
    P->>RE: Evaluate up to 5 ancestor commits in isolated sandboxes
    P->>A5: Candidate matrices + coverage status
    A5-->>P: Advisory recommendation
    P->>H: Request commit-bound approval (if eligible)
```

| Agent | Module | Role | Permitted Tools |
|---|---|---|---|
| **Reproduction Agent** | `agents/reproduction_agent.py` | Extracts expected/actual symptom, plans up to 3 replays | `openapi_discovery.read`, `active_probes.read`, `sandbox.run_probe` |
| **Hypothesis Agent** | `agents/hypothesis_agent.py` | Generates competing falsifiable hypotheses w/ `causal_claim` & `predicted_behavior` | `reproduction_evidence.read`, `openapi_discovery.read`, `git_diff.read`, `runtime_logs.read`, `active_probes.read` |
| **Experiment Agent** | `agents/experiment_agent.py` | Selects relevant validated probes from active profile/user specs | `active_probes.read`, `sandbox.run_probe`, `hypotheses.read` |
| **Verification Agent** | `agents/verification_agent.py` | Independent audit: relevance, duplicates, conflicts, SHA-256 integrity, overrides | `evidence.read`, `evidence.verify_sha256`, `test_results.read`, `conflicts.read`, `hypotheses.read` |
| **Recovery Agent** | `agents/recovery_agent.py` | Advisory safety-gate summary across evaluated ancestor commits | `recovery_candidates.read`, `comparison_matrix.read` |
