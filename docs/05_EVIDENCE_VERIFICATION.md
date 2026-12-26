# 05 — Evidence Verification, Hypothesis Engine & Conflict Detection

## Structured Probe Outcomes (`probe_engine.py`)
- `PASS` — HTTP status and all declarative assertions passed.
- `ASSERTION_FAILED` — App responded, but expected status/field assertion failed (business-logic symptom).
- `ENDPOINT_NOT_FOUND` — Unexpected HTTP `404` (never supports a business-logic hypothesis).
- `CONNECTION_ERROR`, `TIMEOUT`, `INVALID_RESPONSE`, `UNSUPPORTED`, `INCONCLUSIVE` — Non-logic failures separated cleanly from code defects.

## Hypothesis Evaluation Flow (`hypothesis_engine.py`)

```mermaid
flowchart TD
    H["Hypothesis (title + causal_claim + explanation + category)"] --> C["classify_mechanism() — text + category"]
    C --> M["Evaluate every executed probe -> Matrix Cell"]
    M --> V{"Cell Verdict"}
    V --> S["SUPPORTING"]
    V --> X["CONTRADICTING"]
    V --> N["NEUTRAL (unrelated excluded)"]
    V --> I["INCONCLUSIVE (404 / non-logic)"]
    S & X & N & I --> O["refine_overlapping_hypotheses()"]
    O --> R["Final Status: SUPPORTED / REJECTED / INCONCLUSIVE / CONFLICTING"]
```

## Heuristic Evidence Score
`score = S / (S + C + 1)` where `S` = distinct supporting observations and `C` = distinct contradicting observations. **Explicitly documented as a heuristic ratio — NOT a calibrated probability or model confidence percentage.**

## Conflict Detection (`conflict_engine.py`)
- `LOG_VS_TRACE_CONTRADICTION` — Dependency/timeout error log vs. live `db_connected=true` / `cache_fallback_used=false`.
- `HEALTH_VS_FUNCTIONAL_FAILURE` — `/health` HTTP `200` while functional reproduction assertions fail.
- `HYPOTHESIS_VS_PROBE_CONTRADICTION` — Outage claim vs. HTTP `2xx` responses.
- `FLAKY_REPRODUCTION` — Mixed outcomes across repeated runs of identical probe.
- `FIX_VS_REGRESSION_CONFLICT` — Recovery candidate fixes reported incident but introduces new regression failure(s).

## Independent Verification Audit (`verification_agent.py`)
Runs before accepting any diagnosis or recovery:
1. Deduplicates identical `(probe_id, outcome, http_status, actual_summary)` observations.
2. Flags inconsistent probe outcomes across retries.
3. Validates relevance warnings (ensures no `SUPPORTED` hypothesis lacks a `SUPPORTING` cell).
4. Verifies **SHA-256 checksum** of every stored evidence file on disk.
5. Deterministically overrides any LLM output attempting to upgrade `INCONCLUSIVE`/`REJECTED`/`CONFLICTING` to `SUPPORTED`.
